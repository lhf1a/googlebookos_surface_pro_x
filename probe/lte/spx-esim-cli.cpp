// Zero-dependency GSMA SGP.22 eSIM CLI over QMI UIM (AF_QIPCRTR).
// Supports dual-slot switching (Physical Nano-SIM <-> eUICC), ES10a/b/c profile
// & notification management, and ES10b download primitives (paired with ES9+ HTTPS).
#include "sq2-radio-qmi.h"
#include <dirent.h>
#include <signal.h>
#include <cassert>
#include <cctype>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace esim {
using sq2::Bytes;

static const char* kIsdrAidHex = "A0000005591010FFFFFFFF8900000100";

// ---- Direct QRTR discovery (works in both initramfs and Android namespaces) ----
static std::map<unsigned, std::pair<unsigned, unsigned>> discoverQrtr() {
    std::map<unsigned, std::pair<unsigned, unsigned>> out;
    int fd = socket(AF_QIPCRTR, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0) throw std::runtime_error("socket(AF_QIPCRTR) failed");
    sockaddr_qrtr addr{};
    socklen_t slen = sizeof(addr);
    if (getsockname(fd, reinterpret_cast<sockaddr*>(&addr), &slen) < 0) {
        close(fd);
        throw std::runtime_error("getsockname(AF_QIPCRTR) failed");
    }
    qrtr_ctrl_pkt pkt{};
    pkt.cmd = QRTR_TYPE_NEW_LOOKUP;
    sockaddr_qrtr ctrl{};
    ctrl.sq_family = AF_QIPCRTR;
    ctrl.sq_node = addr.sq_node;
    ctrl.sq_port = QRTR_PORT_CTRL;
    if (sendto(fd, &pkt, sizeof(pkt), 0, reinterpret_cast<sockaddr*>(&ctrl), sizeof(ctrl)) < 0) {
        close(fd);
        throw std::runtime_error("sendto(QRTR_TYPE_NEW_LOOKUP) failed");
    }
    auto deadline = sq2::millis() + 3000;
    while (sq2::millis() < deadline) {
        pollfd pfd{fd, POLLIN, 0};
        int rc = poll(&pfd, 1, std::max<int64_t>(1, deadline - sq2::millis()));
        if (rc < 0 && errno == EINTR) continue;
        if (rc <= 0) break;
        qrtr_ctrl_pkt r{};
        ssize_t n = recv(fd, &r, sizeof(r), 0);
        if (n < static_cast<ssize_t>(sizeof(r))) continue;
        if (r.cmd == QRTR_TYPE_NEW_SERVER) {
            unsigned svc = r.server.service;
            unsigned inst = r.server.instance;
            unsigned node = r.server.node;
            unsigned port = r.server.port;
            if (!svc && !inst && !node && !port) break;
            if (svc == 2 || svc == 11) {
                out[svc] = {node, port};
            }
        }
    }
    close(fd);
    return out;
}

class QmiClient {
    int fd_ = -1;
    unsigned txn_ = 0;
public:
    QmiClient(unsigned node, unsigned port) {
        fd_ = socket(AF_QIPCRTR, SOCK_DGRAM | SOCK_CLOEXEC, 0);
        sockaddr_qrtr addr{};
        addr.sq_family = AF_QIPCRTR;
        addr.sq_node = node;
        addr.sq_port = port;
        if (fd_ < 0 || connect(fd_, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) < 0) {
            if (fd_ >= 0) close(fd_);
            throw std::runtime_error("QRTR connect failed");
        }
    }
    ~QmiClient() { if (fd_ >= 0) close(fd_); }
    sq2::Response call(unsigned msg, const Bytes& payload = {}, int timeoutMs = 15000) {
        txn_ = txn_ % 65535 + 1;
        Bytes q{0};
        sq2::put16(q, txn_);
        sq2::put16(q, msg);
        sq2::put16(q, unsigned(payload.size()));
        q.insert(q.end(), payload.begin(), payload.end());
        if (send(fd_, q.data(), q.size(), 0) != static_cast<ssize_t>(q.size()))
            throw std::runtime_error("QMI send failed");
        auto deadline = sq2::millis() + timeoutMs;
        while (sq2::millis() < deadline) {
            pollfd f{fd_, POLLIN, 0};
            int rc = poll(&f, 1, std::max<int64_t>(1, deadline - sq2::millis()));
            if (rc < 0 && errno == EINTR) continue;
            if (rc <= 0) break;
            Bytes b(16384);
            ssize_t n = recv(fd_, b.data(), b.size(), MSG_TRUNC);
            if (n < 7 || n > static_cast<ssize_t>(b.size())) throw std::runtime_error("QMI receive bounds");
            b.resize(size_t(n));
            if (b[0] != 2 || sq2::le16(b.data() + 1) != txn_ || sq2::le16(b.data() + 3) != msg) continue;
            return sq2::decode(b, txn_, msg);
        }
        throw std::runtime_error("QMI timeout");
    }
};

// ---- Base64, Hex, ICCID BCD, JSON helpers ----
static std::string b64Encode(const Bytes& in) {
    static const char* kTab = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string out;
    out.reserve(((in.size() + 2) / 3) * 4);
    for (size_t i = 0; i < in.size(); i += 3) {
        uint32_t v = uint32_t(in[i]) << 16;
        if (i + 1 < in.size()) v |= uint32_t(in[i + 1]) << 8;
        if (i + 2 < in.size()) v |= uint32_t(in[i + 2]);
        out.push_back(kTab[(v >> 18) & 63]);
        out.push_back(kTab[(v >> 12) & 63]);
        out.push_back(i + 1 < in.size() ? kTab[(v >> 6) & 63] : '=');
        out.push_back(i + 2 < in.size() ? kTab[v & 63] : '=');
    }
    return out;
}

static Bytes b64Decode(const std::string& in) {
    int8_t lut[256];
    std::memset(lut, -1, sizeof(lut));
    for (int i = 0; i < 26; ++i) { lut['A' + i] = int8_t(i); lut['a' + i] = int8_t(26 + i); }
    for (int i = 0; i < 10; ++i) lut['0' + i] = int8_t(52 + i);
    lut[int('+')] = 62; lut[int('/')] = 63;
    lut[int('-')] = 62; lut[int('_')] = 63; // URL-safe tolerant
    Bytes out;
    out.reserve((in.size() * 3) / 4);
    uint32_t val = 0;
    int bits = -8;
    for (unsigned char c : in) {
        if (std::isspace(c) || c == '=') continue;
        int8_t d = lut[c];
        if (d < 0) throw std::runtime_error("invalid base64 character");
        val = (val << 6) | uint32_t(d);
        bits += 6;
        if (bits >= 0) {
            out.push_back(uint8_t((val >> bits) & 0xffu));
            bits -= 8;
        }
    }
    return out;
}

static Bytes iccidToBcd(const std::string& iccid) {
    if (iccid.size() < 10 || iccid.size() > 20)
        throw std::runtime_error("invalid ICCID length");
    for (char c : iccid) {
        if (c < '0' || c > '9') throw std::runtime_error("invalid ICCID digit");
    }
    Bytes out;
    out.reserve((iccid.size() + 1) / 2);
    for (size_t i = 0; i < iccid.size(); i += 2) {
        uint8_t lo = uint8_t(iccid[i] - '0');
        uint8_t hi = (i + 1 < iccid.size()) ? uint8_t(iccid[i + 1] - '0') : 0x0f;
        out.push_back(uint8_t((hi << 4) | lo));
    }
    return out;
}

static std::string jsonEsc(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 8);
    for (unsigned char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", c);
                    out += buf;
                } else {
                    out.push_back(char(c));
                }
        }
    }
    return out;
}

// ---- ASN.1 BER-TLV Engine ----
struct TlvNode {
    uint32_t tag = 0;
    size_t rawOff = 0;
    size_t rawLen = 0;
    size_t valOff = 0;
    size_t valLen = 0;
};

static bool parseTlv(const uint8_t* data, size_t size, size_t& pos, TlvNode& node) {
    if (pos >= size) return false;
    size_t start = pos;
    uint32_t tag = data[pos++];
    if ((tag & 0x1fu) == 0x1fu) {
        // Multi-byte tag (up to 3 bytes total)
        int extra = 0;
        do {
            if (pos >= size || ++extra > 2) throw std::runtime_error("BER-TLV truncated tag");
            uint8_t b = data[pos++];
            tag = (tag << 8) | b;
            if ((b & 0x80u) == 0) break;
        } while (true);
    }
    if (pos >= size) throw std::runtime_error("BER-TLV truncated length");
    uint8_t l0 = data[pos++];
    size_t len = 0;
    if ((l0 & 0x80u) == 0) {
        len = l0;
    } else {
        unsigned num = l0 & 0x7fu;
        if (num == 0 || num > 4 || pos + num > size) throw std::runtime_error("BER-TLV invalid length");
        for (unsigned i = 0; i < num; ++i) len = (len << 8) | data[pos++];
    }
    if (len > size - pos) throw std::runtime_error("BER-TLV value exceeds buffer");
    node.tag = tag;
    node.rawOff = start;
    node.valOff = pos;
    node.valLen = len;
    node.rawLen = (pos - start) + len;
    pos += len;
    return true;
}

static std::vector<TlvNode> parseChildren(const uint8_t* data, size_t size) {
    std::vector<TlvNode> out;
    size_t pos = 0;
    TlvNode n;
    while (pos < size) {
        if (!parseTlv(data, size, pos, n)) break;
        out.push_back(n);
    }
    return out;
}

static bool findChild(const uint8_t* data, size_t size, uint32_t tag, TlvNode& out) {
    size_t pos = 0;
    TlvNode n;
    while (pos < size) {
        if (!parseTlv(data, size, pos, n)) break;
        if (n.tag == tag) { out = n; return true; }
    }
    return false;
}

static uint64_t tlvUint(const uint8_t* data, const TlvNode& n) {
    if (n.valLen == 0 || n.valLen > 8) throw std::runtime_error("BER-TLV uint bounds");
    uint64_t v = 0;
    for (size_t i = 0; i < n.valLen; ++i) v = (v << 8) | data[n.valOff + i];
    return v;
}

static std::string tlvString(const uint8_t* data, const TlvNode& n) {
    return std::string(reinterpret_cast<const char*>(data + n.valOff), n.valLen);
}

static Bytes tlvBytes(const uint8_t* data, const TlvNode& n) {
    return Bytes(data + n.valOff, data + n.valOff + n.valLen);
}

static Bytes buildTlv(uint32_t tag, const Bytes& val) {
    Bytes out;
    if (tag > 0xffffu) {
        out.push_back(uint8_t((tag >> 16) & 0xffu));
        out.push_back(uint8_t((tag >> 8) & 0xffu));
        out.push_back(uint8_t(tag & 0xffu));
    } else if (tag > 0xffu) {
        out.push_back(uint8_t((tag >> 8) & 0xffu));
        out.push_back(uint8_t(tag & 0xffu));
    } else {
        out.push_back(uint8_t(tag & 0xffu));
    }
    size_t len = val.size();
    if (len < 0x80) {
        out.push_back(uint8_t(len));
    } else if (len <= 0xff) {
        out.push_back(0x81);
        out.push_back(uint8_t(len));
    } else if (len <= 0xffff) {
        out.push_back(0x82);
        out.push_back(uint8_t((len >> 8) & 0xffu));
        out.push_back(uint8_t(len & 0xffu));
    } else {
        out.push_back(0x83);
        out.push_back(uint8_t((len >> 16) & 0xffu));
        out.push_back(uint8_t((len >> 8) & 0xffu));
        out.push_back(uint8_t(len & 0xffu));
    }
    out.insert(out.end(), val.begin(), val.end());
    return out;
}

static Bytes encodeUintBytes(uint64_t v) {
    Bytes out;
    do {
        out.insert(out.begin(), uint8_t(v & 0xffu));
        v >>= 8;
    } while (v != 0);
    return out;
}

// ---- Signal sq2-radio (SIGUSR1) to refresh Android Telephony immediately ----
static void notifyRadioDaemon() {
    DIR* d = opendir("/proc");
    if (!d) return;
    while (dirent* e = readdir(d)) {
        if (!e->d_name[0] || !std::isdigit(static_cast<unsigned char>(e->d_name[0]))) continue;
        std::string p = std::string("/proc/") + e->d_name + "/comm";
        std::ifstream f(p);
        std::string comm;
        if (std::getline(f, comm) && comm == "sq2-radio") {
            pid_t pid = static_cast<pid_t>(std::strtol(e->d_name, nullptr, 10));
            if (pid > 1) kill(pid, SIGUSR1);
        }
    }
    closedir(d);
}

// ---- ES10x Logical Channel Session ----
class IsdrSession {
    QmiClient& uim_;
    uint8_t slot_ = 1;
    int32_t channel_ = 0;
public:
    explicit IsdrSession(QmiClient& uim, uint8_t slot = 1) : uim_(uim), slot_(slot) {
        auto r = uim_.call(0x0042, sq2::openLogicalChannelRequest(slot_, kIsdrAidHex, -1));
        if (r.error) throw std::runtime_error("open ISD-R logical channel failed (qmi_error=" + std::to_string(r.error) + ")");
        auto res = sq2::openLogicalChannelResponse(r);
        if (res.channelId <= 0) throw std::runtime_error("invalid ISD-R channel ID");
        channel_ = res.channelId;
    }
    ~IsdrSession() {
        if (channel_ > 0) {
            try { uim_.call(0x003f, sq2::closeLogicalChannelRequest(slot_, channel_)); }
            catch (...) {}
        }
    }
    Bytes es10xCommand(const Bytes& der) {
        constexpr size_t kChunk = 240;
        uint8_t cla = (channel_ < 4) ? uint8_t(0x80 | channel_) : uint8_t(0xC0 | (channel_ - 4));
        uint8_t gcla = (channel_ < 4) ? uint8_t(channel_) : uint8_t(0x40 | (channel_ - 4));
        size_t off = 0;
        uint8_t block = 0;
        Bytes acc;
        while (off < der.size() || (der.empty() && block == 0)) {
            size_t n = std::min(kChunk, der.size() - off);
            bool last = (off + n >= der.size());
            Bytes apdu;
            apdu.reserve(6 + n);
            apdu.push_back(cla);
            apdu.push_back(0xE2);
            apdu.push_back(last ? 0x91 : 0x11);
            apdu.push_back(block++);
            apdu.push_back(uint8_t(n));
            apdu.insert(apdu.end(), der.begin() + off, der.begin() + off + n);
            apdu.push_back(0x00);
            off += n;

            auto io = sq2::sendApduResponse(uim_.call(0x003b, sq2::sendApduRequest(slot_, channel_, apdu), 30000));
            if (!io.success) throw std::runtime_error("QMI Send APDU failed");
            if (!last) {
                if (io.sw1 != 0x90 || io.sw2 != 0x00) {
                    char buf[64];
                    std::snprintf(buf, sizeof(buf), "ES10x intermediate SW=%02X%02X", io.sw1, io.sw2);
                    throw std::runtime_error(buf);
                }
                continue;
            }
            acc.insert(acc.end(), io.data.begin(), io.data.end());
            while (io.sw1 == 0x61) {
                Bytes getResp{gcla, 0xC0, 0x00, 0x00, uint8_t(io.sw2)};
                io = sq2::sendApduResponse(uim_.call(0x003b, sq2::sendApduRequest(slot_, channel_, getResp), 30000));
                if (!io.success) throw std::runtime_error("QMI GET RESPONSE failed");
                acc.insert(acc.end(), io.data.begin(), io.data.end());
            }
            if (io.sw1 != 0x90 || io.sw2 != 0x00) {
                char buf[64];
                std::snprintf(buf, sizeof(buf), "ES10x final SW=%02X%02X", io.sw1, io.sw2);
                throw std::runtime_error(buf);
            }
            break;
        }
        return acc;
    }
};

// ---- Pure GSMA SGP.22 Parsers & Builders (unit-testable on host) ----
struct ProfileEntry {
    std::string iccid;
    std::string isdpAid;
    std::string state; // enabled | disabled
    std::string nickname;
    std::string provider;
    std::string name;
    std::string pclass; // test | provisioning | operational | unknown
};

static std::vector<ProfileEntry> parseProfilesInfo(const Bytes& resp) {
    TlvNode root, listNode;
    if (!findChild(resp.data(), resp.size(), 0xBF2D, root))
        throw std::runtime_error("GetProfilesInfo missing BF2D");
    if (!findChild(resp.data() + root.valOff, root.valLen, 0xA0, listNode))
        throw std::runtime_error("GetProfilesInfo missing A0");
    std::vector<ProfileEntry> out;
    auto items = parseChildren(resp.data() + root.valOff + listNode.valOff, listNode.valLen);
    const uint8_t* listBase = resp.data() + root.valOff + listNode.valOff;
    for (const auto& item : items) {
        if (item.tag != 0xE3) continue;
        const uint8_t* pBase = listBase + item.valOff;
        auto fields = parseChildren(pBase, item.valLen);
        ProfileEntry e;
        e.state = "disabled";
        e.pclass = "operational";
        for (const auto& f : fields) {
            switch (f.tag) {
                case 0x5A: e.iccid = sq2::bcd(tlvBytes(pBase, f)); break;
                case 0x4F: e.isdpAid = sq2::hex(tlvBytes(pBase, f)); break;
                case 0x9F70: e.state = (tlvUint(pBase, f) == 1) ? "enabled" : "disabled"; break;
                case 0x90: e.nickname = tlvString(pBase, f); break;
                case 0x91: e.provider = tlvString(pBase, f); break;
                case 0x92: e.name = tlvString(pBase, f); break;
                case 0x95: {
                    uint64_t cls = tlvUint(pBase, f);
                    e.pclass = cls == 0 ? "test" : cls == 1 ? "provisioning" : cls == 2 ? "operational" : "unknown";
                    break;
                }
            }
        }
        if (!e.iccid.empty()) out.push_back(std::move(e));
    }
    return out;
}

struct NotificationEntry {
    uint64_t seq = 0;
    std::string operation;
    std::string address;
    std::string iccid;
};

static std::vector<NotificationEntry> parseNotificationsList(const Bytes& resp) {
    TlvNode root, listNode;
    if (!findChild(resp.data(), resp.size(), 0xBF28, root))
        throw std::runtime_error("ListNotification missing BF28");
    if (!findChild(resp.data() + root.valOff, root.valLen, 0xA0, listNode))
        return {};
    std::vector<NotificationEntry> out;
    const uint8_t* base = resp.data() + root.valOff + listNode.valOff;
    for (const auto& item : parseChildren(base, listNode.valLen)) {
        if (item.tag != 0xBF2F) continue;
        const uint8_t* mBase = base + item.valOff;
        NotificationEntry e;
        for (const auto& f : parseChildren(mBase, item.valLen)) {
            switch (f.tag) {
                case 0x80: e.seq = tlvUint(mBase, f); break;
                case 0x81: {
                    if (f.valLen >= 2) {
                        uint8_t bits = mBase[f.valOff + 1];
                        if (bits & 0x80) e.operation = "install";
                        else if (bits & 0x40) e.operation = "enable";
                        else if (bits & 0x20) e.operation = "disable";
                        else if (bits & 0x10) e.operation = "delete";
                        else e.operation = "other";
                    }
                    break;
                }
                case 0x0C: e.address = tlvString(mBase, f); break;
                case 0x5A: e.iccid = sq2::bcd(tlvBytes(mBase, f)); break;
            }
        }
        out.push_back(std::move(e));
    }
    return out;
}

struct EuiccInfoSummary {
    std::string eid;
    std::string svn;
    std::string profileVersion;
    std::string firmwareVersion;
    uint64_t freeNvm = 0;
    uint64_t freeRam = 0;
    std::string defaultDp;
    std::string rootDs;
    std::vector<std::string> ciPkIds;
};

static std::string parseVersion3(const uint8_t* p, size_t len) {
    if (len < 3) return "";
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%u.%u.%u", p[0], p[1], p[2]);
    return buf;
}

static void parseEuiccInfo1(const Bytes& resp, EuiccInfoSummary& info) {
    TlvNode root;
    if (!findChild(resp.data(), resp.size(), 0xBF20, root)) return;
    const uint8_t* base = resp.data() + root.valOff;
    for (const auto& f : parseChildren(base, root.valLen)) {
        if (f.tag == 0x82 && info.svn.empty()) info.svn = parseVersion3(base + f.valOff, f.valLen);
        if (f.tag == 0xA9 && info.ciPkIds.empty()) {
            const uint8_t* cBase = base + f.valOff;
            for (const auto& c : parseChildren(cBase, f.valLen)) {
                if (c.tag == 0x04) info.ciPkIds.push_back(sq2::hex(tlvBytes(cBase, c)));
            }
        }
    }
}

static void parseEuiccInfo2(const Bytes& resp, EuiccInfoSummary& info) {
    TlvNode root;
    if (!findChild(resp.data(), resp.size(), 0xBF22, root)) return;
    const uint8_t* base = resp.data() + root.valOff;
    for (const auto& f : parseChildren(base, root.valLen)) {
        switch (f.tag) {
            case 0x82: info.profileVersion = parseVersion3(base + f.valOff, f.valLen); break;
            case 0x83: info.svn = parseVersion3(base + f.valOff, f.valLen); break;
            case 0x84: info.firmwareVersion = parseVersion3(base + f.valOff, f.valLen); break;
            case 0x85: {
                // ExtCardResource ::= OCTET STRING containing BER-TLV tags 81 (apps), 82 (freeNVM), 83 (freeRAM)
                const uint8_t* eBase = base + f.valOff;
                try {
                    for (const auto& ef : parseChildren(eBase, f.valLen)) {
                        if (ef.tag == 0x82) info.freeNvm = tlvUint(eBase, ef);
                        else if (ef.tag == 0x83) info.freeRam = tlvUint(eBase, ef);
                    }
                } catch (...) {}
                break;
            }
            case 0xA9: {
                info.ciPkIds.clear();
                const uint8_t* cBase = base + f.valOff;
                for (const auto& c : parseChildren(cBase, f.valLen)) {
                    if (c.tag == 0x04) info.ciPkIds.push_back(sq2::hex(tlvBytes(cBase, c)));
                }
                break;
            }
        }
    }
}

struct BppInstallResult {
    bool hasResult = false;
    bool ok = false;
    uint64_t seq = 0;
    std::string iccid;
    int bppCommandId = -1;
    int errorReason = -1;
};

static BppInstallResult parseProfileInstallResult(const Bytes& resp) {
    BppInstallResult out;
    if (resp.empty()) return out;
    TlvNode r37, r27, meta, fin;
    if (!findChild(resp.data(), resp.size(), 0xBF37, r37)) return out;
    const uint8_t* b37 = resp.data() + r37.valOff;
    if (!findChild(b37, r37.valLen, 0xBF27, r27)) return out;
    const uint8_t* b27 = b37 + r27.valOff;
    out.hasResult = true;
    if (findChild(b27, r27.valLen, 0xBF2F, meta)) {
        const uint8_t* bm = b27 + meta.valOff;
        TlvNode t;
        if (findChild(bm, meta.valLen, 0x80, t)) out.seq = tlvUint(bm, t);
        if (findChild(bm, meta.valLen, 0x5A, t)) out.iccid = sq2::bcd(tlvBytes(bm, t));
    }
    if (findChild(b27, r27.valLen, 0xA2, fin)) {
        const uint8_t* bf = b27 + fin.valOff;
        auto kids = parseChildren(bf, fin.valLen);
        if (!kids.empty()) {
            if (kids[0].tag == 0xA0) {
                out.ok = true;
            } else if (kids[0].tag == 0xA1) {
                out.ok = false;
                const uint8_t* be = bf + kids[0].valOff;
                for (const auto& ef : parseChildren(be, kids[0].valLen)) {
                    if (ef.tag == 0x80) out.bppCommandId = int(tlvUint(be, ef));
                    else if (ef.tag == 0x81) out.errorReason = int(tlvUint(be, ef));
                }
            }
        }
    }
    return out;
}

// GSMA SGP.22 §5.7.20 BPP segmentation
static std::vector<Bytes> splitBoundProfilePackage(const Bytes& bpp) {
    TlvNode root;
    if (!findChild(bpp.data(), bpp.size(), 0xBF36, root))
        throw std::runtime_error("BPP missing BF36 root tag");
    const uint8_t* base = bpp.data() + root.valOff;
    std::vector<Bytes> segments;

    // 1. BF36 header + BF23 initialiseSecureChannelRequest
    TlvNode n23;
    if (!findChild(base, root.valLen, 0xBF23, n23))
        throw std::runtime_error("BPP missing BF23 initialiseSecureChannelRequest");
    Bytes seg1(bpp.begin() + root.rawOff, bpp.begin() + root.valOff);
    seg1.insert(seg1.end(), base + n23.rawOff, base + n23.rawOff + n23.rawLen);
    segments.push_back(std::move(seg1));

    // 2. A0 firstSequenceOf87
    TlvNode nA0;
    if (!findChild(base, root.valLen, 0xA0, nA0))
        throw std::runtime_error("BPP missing A0 firstSequenceOf87");
    segments.emplace_back(base + nA0.rawOff, base + nA0.rawOff + nA0.rawLen);

    // 3. A1 sequenceOf88: header first, then each 88 element
    TlvNode nA1;
    if (!findChild(base, root.valLen, 0xA1, nA1))
        throw std::runtime_error("BPP missing A1 sequenceOf88");
    segments.emplace_back(base + nA1.rawOff, base + nA1.valOff);
    const uint8_t* bA1 = base + nA1.valOff;
    for (const auto& child : parseChildren(bA1, nA1.valLen)) {
        segments.emplace_back(bA1 + child.rawOff, bA1 + child.rawOff + child.rawLen);
    }

    // 4. Optional A2 secondSequenceOf87
    TlvNode nA2;
    if (findChild(base, root.valLen, 0xA2, nA2)) {
        segments.emplace_back(base + nA2.rawOff, base + nA2.rawOff + nA2.rawLen);
    }

    // 5. A3 sequenceOf86: header first, then each 86 element
    TlvNode nA3;
    if (!findChild(base, root.valLen, 0xA3, nA3))
        throw std::runtime_error("BPP missing A3 sequenceOf86");
    segments.emplace_back(base + nA3.rawOff, base + nA3.valOff);
    const uint8_t* bA3 = base + nA3.valOff;
    for (const auto& child : parseChildren(bA3, nA3.valLen)) {
        segments.emplace_back(bA3 + child.rawOff, bA3 + child.rawOff + child.rawLen);
    }

    return segments;
}

static Bytes buildAuthenticateServerReq(const Bytes& serverSigned1, const Bytes& serverSig1,
                                        const Bytes& ciPkId, const Bytes& serverCert,
                                        const std::string& matchingId, const std::string& imeiDigits) {
    // DeviceInfo: tac (80, 4 bytes BCD) + deviceCapabilities (A1: eutran 83 03 0D 00 00) + optional imei (82, 8 bytes BCD)
    std::string tacStr = (imeiDigits.size() >= 8) ? imeiDigits.substr(0, 8) : "35290611";
    Bytes tacBcd;
    for (size_t i = 0; i < 8; i += 2) {
        tacBcd.push_back(uint8_t(((tacStr[i] - '0') << 4) | (tacStr[i + 1] - '0')));
    }
    Bytes devCaps = buildTlv(0xA1, buildTlv(0x83, {0x0D, 0x00, 0x00}));
    Bytes devInfoBody = buildTlv(0x80, tacBcd);
    devInfoBody.insert(devInfoBody.end(), devCaps.begin(), devCaps.end());
    if (imeiDigits.size() == 15) {
        Bytes ib;
        for (size_t i = 0; i < 15; i += 2) {
            uint8_t lo = uint8_t(imeiDigits[i] - '0');
            uint8_t hi = (i + 1 < 15) ? uint8_t(imeiDigits[i + 1] - '0') : 0x0f;
            ib.push_back(uint8_t((hi << 4) | lo));
        }
        Bytes imeiTlv = buildTlv(0x82, ib);
        devInfoBody.insert(devInfoBody.end(), imeiTlv.begin(), imeiTlv.end());
    }
    Bytes devInfo = buildTlv(0xA1, devInfoBody);
    Bytes matchTlv = buildTlv(0x80, Bytes(matchingId.begin(), matchingId.end()));
    Bytes ctxInner;
    ctxInner.insert(ctxInner.end(), matchTlv.begin(), matchTlv.end());
    ctxInner.insert(ctxInner.end(), devInfo.begin(), devInfo.end());
    Bytes ctxParams1 = buildTlv(0xA0, buildTlv(0xA0, ctxInner));

    Bytes body;
    body.insert(body.end(), serverSigned1.begin(), serverSigned1.end());
    body.insert(body.end(), serverSig1.begin(), serverSig1.end());
    body.insert(body.end(), ciPkId.begin(), ciPkId.end());
    body.insert(body.end(), serverCert.begin(), serverCert.end());
    body.insert(body.end(), ctxParams1.begin(), ctxParams1.end());
    return buildTlv(0xBF38, body);
}

static Bytes buildPrepareDownloadReq(const Bytes& smdpSigned2, const Bytes& smdpSig2,
                                     const Bytes& hashCc, const Bytes& smdpCert) {
    Bytes body;
    body.insert(body.end(), smdpSigned2.begin(), smdpSigned2.end());
    body.insert(body.end(), smdpSig2.begin(), smdpSig2.end());
    if (!hashCc.empty()) {
        Bytes h = buildTlv(0x04, hashCc);
        body.insert(body.end(), h.begin(), h.end());
    }
    body.insert(body.end(), smdpCert.begin(), smdpCert.end());
    return buildTlv(0xBF21, body);
}

static std::map<std::string, std::string> readKvFile(const std::string& path) {
    std::ifstream f(path);
    if (!f) throw std::runtime_error("cannot open input file: " + path);
    std::map<std::string, std::string> out;
    std::string line;
    while (std::getline(f, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        size_t eq = line.find('=');
        if (eq == std::string::npos) continue;
        out[line.substr(0, eq)] = line.substr(eq + 1);
    }
    return out;
}

static std::string readWholeFile(const std::string& path) {
    std::ifstream f(path);
    if (!f) throw std::runtime_error("cannot open file: " + path);
    std::ostringstream ss;
    ss << f.rdbuf();
    return ss.str();
}

// ---- Command Implementations ----
static void printStatusJson(QmiClient& uim, QmiClient* dms) {
    auto slots = sq2::slotsStatus(uim.call(0x0047));
    int activePhys = 0;
    int euiccSlot = 0;
    std::string euiccEid;
    for (size_t i = 0; i < slots.size(); ++i) {
        if (slots[i].slotStatus == 1) activePhys = int(i + 1);
        if (slots[i].isEuicc) {
            euiccSlot = int(i + 1);
            if (!slots[i].eid.empty()) euiccEid = slots[i].eid;
        }
    }
    unsigned cardState = 0, cardApps = 0;
    try {
        auto r2f = uim.call(0x002f);
        if (!r2f.error) {
            auto cs = sq2::cards(r2f.get(0x10));
            if (!cs.empty()) {
                cardState = cs[0].state;
                cardApps = unsigned(cs[0].apps.size());
            }
        }
    } catch (...) {}

    int modemMode = -1;
    if (dms) {
        try {
            auto rm = dms->call(0x002d);
            if (!rm.error && rm.get(1).size() == 1) modemMode = rm.get(1)[0];
        } catch (...) {}
    }

    std::printf("{\"active_physical_slot\":%d,\"euicc_slot\":%d,\"euicc_eid\":\"%s\","
                "\"card_state\":%u,\"card_apps\":%u,\"modem_mode\":%d,\"slots\":[",
                activePhys, euiccSlot, jsonEsc(euiccEid).c_str(), cardState, cardApps, modemMode);
    for (size_t i = 0; i < slots.size(); ++i) {
        const auto& s = slots[i];
        const char* csStr = s.cardStatus == 2 ? "present" : s.cardStatus == 1 ? "absent" : "unknown";
        const char* ssStr = s.slotStatus == 1 ? "active" : "inactive";
        if (i) std::printf(",");
        std::printf("{\"physical_slot\":%zu,\"card_state\":\"%s\",\"slot_state\":\"%s\","
                    "\"logical_slot\":%u,\"is_euicc\":%s,\"atr\":\"%s\",\"eid\":\"%s\",\"iccid\":\"%s\"}",
                    i + 1, csStr, ssStr, s.logicalSlot, s.isEuicc ? "true" : "false",
                    jsonEsc(s.atr).c_str(), jsonEsc(s.eid).c_str(), jsonEsc(s.iccid).c_str());
    }
    std::printf("]}\n");
}

static void requireEuiccActive(QmiClient& uim) {
    auto slots = sq2::slotsStatus(uim.call(0x0047));
    for (const auto& s : slots) {
        if (s.isEuicc && s.slotStatus == 1) return;
    }
    throw std::runtime_error("eSIM slot is not active; switch to eSIM slot first");
}

static int parseSimpleResult(const Bytes& resp, uint32_t rootTag) {
    TlvNode root, code;
    if (!findChild(resp.data(), resp.size(), rootTag, root))
        throw std::runtime_error("missing expected ES10c response tag");
    if (!findChild(resp.data() + root.valOff, root.valLen, 0x80, code))
        throw std::runtime_error("missing ES10c result code tag 0x80");
    return int(tlvUint(resp.data() + root.valOff, code));
}

static int runSelftest() {
    // 1. Base64 round-trip
    Bytes raw{0x00, 0x01, 0x02, 0xfe, 0xff, 0x55, 0xaa};
    assert(b64Decode(b64Encode(raw)) == raw);
    // 2. ICCID swapped-BCD round-trip
    Bytes ib = iccidToBcd("89104100000018032071");
    assert(sq2::hex(ib) == "98011400000081300217");
    assert(sq2::bcd(ib) == "89104100000018032071");
    Bytes ibOdd = iccidToBcd("8910410000001803207");
    assert(sq2::bcd(ibOdd) == "8910410000001803207");
    // 3. Real Surface Pro X SQ2 ST33J2M0 GetProfilesInfo (309 bytes)
    Bytes realProfiles = sq2::unhex(
        "BF2D820130A082012CE33D5A0A980114000000813002174F10A0000005591010FFFFFFFF8900001201"
        "9F700100910B476967536B792050524F569209476967536B79204D50950101"
        "E34E5A0A981000000000000000064F10A0000005591010FFFFFFFF8900A000009F700100"
        "91094D6963726F736F6674921C4E6574776F726B2053696D756C61746F72202D204D696C656E616765950100"
        "E34C5A0A981000000000000000874F10A0000005591010FFFFFFFF8900A001009F700100"
        "91094D6963726F736F6674921A4E6574776F726B2053696D756C61746F72202D20584F52203634950100"
        "E34D5A0A981000000000000000684F10A0000005591010FFFFFFFF8900A002009F700100"
        "91094D6963726F736F6674921B4E6574776F726B2053696D756C61746F72202D20584F5220313238950100");
    auto profs = parseProfilesInfo(realProfiles);
    assert(profs.size() == 4);
    assert(profs[0].iccid == "89104100000018032071");
    assert(profs[0].provider == "GigSky PROV");
    assert(profs[0].name == "GigSky MP");
    assert(profs[0].state == "disabled");
    assert(profs[0].pclass == "provisioning");
    assert(profs[1].provider == "Microsoft");
    assert(profs[1].pclass == "test");
    // 4. Real Surface Pro X SQ2 GetEUICCInfo1 (56 bytes)
    Bytes realInfo1 = sq2::unhex(
        "BF20358203020200A916041481370F5125D0B1D408D4C3B232E6D25E795BEBFB"
        "AA16041481370F5125D0B1D408D4C3B232E6D25E795BEBFB");
    EuiccInfoSummary summary;
    parseEuiccInfo1(realInfo1, summary);
    assert(summary.svn == "2.2.0");
    assert(summary.ciPkIds.size() == 1);
    assert(summary.ciPkIds[0] == "81370F5125D0B1D408D4C3B232E6D25E795BEBFB");
    // 5. BPP segmentation test (with BF23, A0, A1(2x88), A2, A3(2x86))
    Bytes m23 = buildTlv(0xBF23, {0x01, 0x02});
    Bytes mA0 = buildTlv(0xA0, buildTlv(0x87, {0x03}));
    Bytes c88a = buildTlv(0x88, {0x04});
    Bytes c88b = buildTlv(0x88, {0x05});
    Bytes a1Body = c88a; a1Body.insert(a1Body.end(), c88b.begin(), c88b.end());
    Bytes mA1 = buildTlv(0xA1, a1Body);
    Bytes mA2 = buildTlv(0xA2, buildTlv(0x87, {0x06}));
    Bytes c86a = buildTlv(0x86, {0x07, 0x08});
    Bytes c86b = buildTlv(0x86, {0x09});
    Bytes a3Body = c86a; a3Body.insert(a3Body.end(), c86b.begin(), c86b.end());
    Bytes mA3 = buildTlv(0xA3, a3Body);
    Bytes bppBody;
    for (const auto& part : {m23, mA0, mA1, mA2, mA3}) bppBody.insert(bppBody.end(), part.begin(), part.end());
    Bytes bpp = buildTlv(0xBF36, bppBody);
    auto segs = splitBoundProfilePackage(bpp);
    assert(segs.size() == 9); // BF36+BF23, A0, A1hdr, 88a, 88b, A2, A3hdr, 86a, 86b
    assert(segs[1] == mA0);
    assert(segs[3] == c88a && segs[4] == c88b);
    assert(segs[5] == mA2);
    assert(segs[7] == c86a && segs[8] == c86b);
    // 6. ProfileInstallationResult success & error parsing
    Bytes metaOk = buildTlv(0xBF2F, [&]{
        Bytes b = buildTlv(0x80, {0x07});
        Bytes ic = buildTlv(0x5A, ib);
        b.insert(b.end(), ic.begin(), ic.end());
        return b;
    }());
    Bytes okRes = buildTlv(0xBF37, buildTlv(0xBF27, [&]{
        Bytes b = metaOk;
        Bytes fin = buildTlv(0xA2, buildTlv(0xA0, buildTlv(0x4F, {0xA0, 0x00})));
        b.insert(b.end(), fin.begin(), fin.end());
        return b;
    }()));
    auto rOk = parseProfileInstallResult(okRes);
    assert(rOk.hasResult && rOk.ok && rOk.seq == 7 && rOk.iccid == "89104100000018032071");
    Bytes errRes = buildTlv(0xBF37, buildTlv(0xBF27, [&]{
        Bytes b = metaOk;
        Bytes errInner = buildTlv(0x80, {0x05});
        Bytes eReason = buildTlv(0x81, {0x02});
        errInner.insert(errInner.end(), eReason.begin(), eReason.end());
        Bytes fin = buildTlv(0xA2, buildTlv(0xA1, errInner));
        b.insert(b.end(), fin.begin(), fin.end());
        return b;
    }()));
    auto rErr = parseProfileInstallResult(errRes);
    assert(rErr.hasResult && !rErr.ok && rErr.bppCommandId == 5 && rErr.errorReason == 2);
    // 7. Notification list parsing
    Bytes notifResp = buildTlv(0xBF28, buildTlv(0xA0, buildTlv(0xBF2F, [&]{
        Bytes b = buildTlv(0x80, {0x03});
        Bytes op = buildTlv(0x81, {0x04, 0x80}); // install
        Bytes addr = buildTlv(0x0C, Bytes({'s','m','d','p','.','e','x','a','m','p','l','e'}));
        Bytes ic = buildTlv(0x5A, ib);
        b.insert(b.end(), op.begin(), op.end());
        b.insert(b.end(), addr.begin(), addr.end());
        b.insert(b.end(), ic.begin(), ic.end());
        return b;
    }())));
    auto notifs = parseNotificationsList(notifResp);
    assert(notifs.size() == 1 && notifs[0].seq == 3 && notifs[0].operation == "install" &&
           notifs[0].address == "smdp.example" && notifs[0].iccid == "89104100000018032071");
    // 8. AuthenticateServerRequest builder
    Bytes authReq = buildAuthenticateServerReq(
        buildTlv(0x30, {0x01}), buildTlv(0x5F37, {0x02}),
        buildTlv(0x04, {0x03}), buildTlv(0x30, {0x04}), "MATCH-123", "352906110000001");
    TlvNode authRoot;
    assert(findChild(authReq.data(), authReq.size(), 0xBF38, authRoot));
    std::puts("PASS spx-esim-cli selftest (BER-TLV, Base64, ICCID BCD, real SQ2 profiles/info1, BPP split, install result, notifications)");
    return 0;
}

} // namespace esim

int main(int argc, char** argv) {
    using namespace esim;
    try {
        if (argc < 2) {
            std::fprintf(stderr, "Usage: spx-esim-cli <selftest|status|switch-slot|chip-info|list-profiles|"
                                 "enable-profile|disable-profile|delete-profile|set-nickname|"
                                 "list-notifications|retrieve-notification|remove-notification|"
                                 "download-init|download-auth|download-prepare|download-load-bpp|cancel-session>\n");
            return 2;
        }
        std::string cmd = argv[1];
        if (cmd == "selftest") return runSelftest();

        auto svcs = discoverQrtr();
        if (!svcs.count(11)) throw std::runtime_error("QMI UIM service unavailable");
        QmiClient uim(svcs[11].first, svcs[11].second);
        std::unique_ptr<QmiClient> dms;
        if (svcs.count(2)) dms.reset(new QmiClient(svcs[2].first, svcs[2].second));

        if (cmd == "status") {
            printStatusJson(uim, dms.get());
            return 0;
        }
        if (cmd == "switch-slot") {
            if (argc != 3) throw std::runtime_error("switch-slot requires <1|2>");
            unsigned target = static_cast<unsigned>(std::strtoul(argv[2], nullptr, 10));
            auto slots = sq2::slotsStatus(uim.call(0x0047));
            if (target < 1 || target > slots.size()) throw std::runtime_error("physical slot out of range");
            if (slots[target - 1].slotStatus != 1) {
                auto r = uim.call(0x0046, sq2::switchSlotRequest(1, target));
                if (r.error) throw std::runtime_error("QMI switch slot failed (err=" + std::to_string(r.error) + ")");
                for (int i = 0; i < 20; ++i) {
                    usleep(200000);
                    auto cur = sq2::slotsStatus(uim.call(0x0047));
                    if (target <= cur.size() && cur[target - 1].slotStatus == 1) break;
                }
            }
            notifyRadioDaemon();
            printStatusJson(uim, dms.get());
            return 0;
        }
        if (cmd == "chip-info") {
            requireEuiccActive(uim);
            IsdrSession sess(uim);
            EuiccInfoSummary info;
            auto rEid = sess.es10xCommand(buildTlv(0xBF3E, buildTlv(0x5C, {0x5A})));
            TlvNode r3e, t5a;
            if (findChild(rEid.data(), rEid.size(), 0xBF3E, r3e) &&
                findChild(rEid.data() + r3e.valOff, r3e.valLen, 0x5A, t5a)) {
                info.eid = sq2::hex(tlvBytes(rEid.data() + r3e.valOff, t5a));
            }
            parseEuiccInfo1(sess.es10xCommand(buildTlv(0xBF20, {})), info);
            try { parseEuiccInfo2(sess.es10xCommand(buildTlv(0xBF22, {})), info); } catch (...) {}
            try {
                auto rAddr = sess.es10xCommand(buildTlv(0xBF3C, {}));
                TlvNode r3c, t;
                if (findChild(rAddr.data(), rAddr.size(), 0xBF3C, r3c)) {
                    const uint8_t* b = rAddr.data() + r3c.valOff;
                    if (findChild(b, r3c.valLen, 0x80, t)) info.defaultDp = tlvString(b, t);
                    if (findChild(b, r3c.valLen, 0x81, t)) info.rootDs = tlvString(b, t);
                }
            } catch (...) {}
            std::printf("{\"eid\":\"%s\",\"svn\":\"%s\",\"profile_version\":\"%s\",\"firmware_version\":\"%s\","
                        "\"free_nvm\":%llu,\"free_ram\":%llu,\"default_dp\":\"%s\",\"root_ds\":\"%s\",\"ci_pkids\":[",
                        jsonEsc(info.eid).c_str(), jsonEsc(info.svn).c_str(),
                        jsonEsc(info.profileVersion).c_str(), jsonEsc(info.firmwareVersion).c_str(),
                        static_cast<unsigned long long>(info.freeNvm), static_cast<unsigned long long>(info.freeRam),
                        jsonEsc(info.defaultDp).c_str(), jsonEsc(info.rootDs).c_str());
            for (size_t i = 0; i < info.ciPkIds.size(); ++i) {
                if (i) std::printf(",");
                std::printf("\"%s\"", jsonEsc(info.ciPkIds[i]).c_str());
            }
            std::printf("]}\n");
            return 0;
        }
        if (cmd == "list-profiles") {
            requireEuiccActive(uim);
            IsdrSession sess(uim);
            auto profs = parseProfilesInfo(sess.es10xCommand(buildTlv(0xBF2D, {})));
            std::printf("{\"profiles\":[");
            for (size_t i = 0; i < profs.size(); ++i) {
                const auto& p = profs[i];
                if (i) std::printf(",");
                std::printf("{\"iccid\":\"%s\",\"isdp_aid\":\"%s\",\"state\":\"%s\","
                            "\"nickname\":\"%s\",\"provider\":\"%s\",\"name\":\"%s\",\"class\":\"%s\"}",
                            jsonEsc(p.iccid).c_str(), jsonEsc(p.isdpAid).c_str(), jsonEsc(p.state).c_str(),
                            jsonEsc(p.nickname).c_str(), jsonEsc(p.provider).c_str(),
                            jsonEsc(p.name).c_str(), jsonEsc(p.pclass).c_str());
            }
            std::printf("]}\n");
            return 0;
        }
        if (cmd == "enable-profile" || cmd == "disable-profile") {
            if (argc != 3) throw std::runtime_error(cmd + " requires <iccid>");
            requireEuiccActive(uim);
            Bytes ib = iccidToBcd(argv[2]);
            Bytes body = buildTlv(0xA0, buildTlv(0x5A, ib));
            Bytes rf = buildTlv(0x81, {0xFF}); // refreshFlag = true
            body.insert(body.end(), rf.begin(), rf.end());
            uint32_t tag = (cmd == "enable-profile") ? 0xBF31 : 0xBF32;
            int code = -1;
            {
                IsdrSession sess(uim);
                code = parseSimpleResult(sess.es10xCommand(buildTlv(tag, body)), tag);
            }
            if (code == 0) {
                usleep(600000);
                notifyRadioDaemon();
            }
            std::printf("{\"ok\":%s,\"result\":%d}\n", code == 0 ? "true" : "false", code);
            return code == 0 ? 0 : 1;
        }
        if (cmd == "delete-profile") {
            if (argc != 3) throw std::runtime_error("delete-profile requires <iccid>");
            requireEuiccActive(uim);
            Bytes ib = iccidToBcd(argv[2]);
            int code = -1;
            {
                IsdrSession sess(uim);
                code = parseSimpleResult(sess.es10xCommand(buildTlv(0xBF33, buildTlv(0x5A, ib))), 0xBF33);
            }
            if (code == 0) notifyRadioDaemon();
            std::printf("{\"ok\":%s,\"result\":%d}\n", code == 0 ? "true" : "false", code);
            return code == 0 ? 0 : 1;
        }
        if (cmd == "set-nickname") {
            if (argc != 4) throw std::runtime_error("set-nickname requires <iccid> <nickname>");
            requireEuiccActive(uim);
            std::string nick = argv[3];
            if (nick.size() > 64) throw std::runtime_error("nickname exceeds 64 bytes");
            Bytes body = buildTlv(0x5A, iccidToBcd(argv[2]));
            Bytes nt = buildTlv(0x90, Bytes(nick.begin(), nick.end()));
            body.insert(body.end(), nt.begin(), nt.end());
            int code = -1;
            {
                IsdrSession sess(uim);
                code = parseSimpleResult(sess.es10xCommand(buildTlv(0xBF29, body)), 0xBF29);
            }
            std::printf("{\"ok\":%s,\"result\":%d}\n", code == 0 ? "true" : "false", code);
            return code == 0 ? 0 : 1;
        }
        if (cmd == "list-notifications") {
            requireEuiccActive(uim);
            IsdrSession sess(uim);
            auto list = parseNotificationsList(sess.es10xCommand(buildTlv(0xBF28, {})));
            std::printf("{\"notifications\":[");
            for (size_t i = 0; i < list.size(); ++i) {
                const auto& n = list[i];
                if (i) std::printf(",");
                std::printf("{\"seq\":%llu,\"operation\":\"%s\",\"address\":\"%s\",\"iccid\":\"%s\"}",
                            static_cast<unsigned long long>(n.seq), jsonEsc(n.operation).c_str(),
                            jsonEsc(n.address).c_str(), jsonEsc(n.iccid).c_str());
            }
            std::printf("]}\n");
            return 0;
        }
        if (cmd == "retrieve-notification") {
            if (argc != 3) throw std::runtime_error("retrieve-notification requires <seq>");
            requireEuiccActive(uim);
            uint64_t seq = std::strtoull(argv[2], nullptr, 10);
            IsdrSession sess(uim);
            auto resp = sess.es10xCommand(buildTlv(0xBF2B, buildTlv(0xA0, buildTlv(0x80, encodeUintBytes(seq)))));
            TlvNode root, listNode;
            if (!findChild(resp.data(), resp.size(), 0xBF2B, root) ||
                !findChild(resp.data() + root.valOff, root.valLen, 0xA0, listNode)) {
                throw std::runtime_error("notification not found");
            }
            const uint8_t* lBase = resp.data() + root.valOff + listNode.valOff;
            auto kids = parseChildren(lBase, listNode.valLen);
            if (kids.empty()) throw std::runtime_error("empty notification payload");
            Bytes pending(lBase + kids[0].rawOff, lBase + kids[0].rawOff + kids[0].rawLen);
            std::string addr;
            // Extract notificationAddress from BF2F inside BF37/BF27 or 30/BF2F
            TlvNode t1, t2;
            const uint8_t* p = lBase + kids[0].valOff;
            size_t plen = kids[0].valLen;
            if (kids[0].tag == 0xBF37 && findChild(p, plen, 0xBF27, t1)) {
                p += t1.valOff; plen = t1.valLen;
            }
            if (findChild(p, plen, 0xBF2F, t1) && findChild(p + t1.valOff, t1.valLen, 0x0C, t2)) {
                addr = tlvString(p + t1.valOff, t2);
            }
            std::printf("{\"seq\":%llu,\"address\":\"%s\",\"pending_notification_b64\":\"%s\"}\n",
                        static_cast<unsigned long long>(seq), jsonEsc(addr).c_str(), b64Encode(pending).c_str());
            return 0;
        }
        if (cmd == "remove-notification") {
            if (argc != 3) throw std::runtime_error("remove-notification requires <seq>");
            requireEuiccActive(uim);
            uint64_t seq = std::strtoull(argv[2], nullptr, 10);
            IsdrSession sess(uim);
            int code = parseSimpleResult(sess.es10xCommand(buildTlv(0xBF30, buildTlv(0x80, encodeUintBytes(seq)))), 0xBF30);
            std::printf("{\"ok\":%s,\"result\":%d}\n", code == 0 ? "true" : "false", code);
            return code == 0 ? 0 : 1;
        }
        if (cmd == "download-init") {
            requireEuiccActive(uim);
            IsdrSession sess(uim);
            auto rCh = sess.es10xCommand(buildTlv(0xBF2E, {}));
            TlvNode r2e, t80;
            if (!findChild(rCh.data(), rCh.size(), 0xBF2E, r2e) ||
                !findChild(rCh.data() + r2e.valOff, r2e.valLen, 0x80, t80))
                throw std::runtime_error("GetEUICCChallenge failed");
            Bytes ch = tlvBytes(rCh.data() + r2e.valOff, t80);
            Bytes info1 = sess.es10xCommand(buildTlv(0xBF20, {}));
            std::printf("{\"euicc_challenge_b64\":\"%s\",\"euicc_info1_b64\":\"%s\"}\n",
                        b64Encode(ch).c_str(), b64Encode(info1).c_str());
            return 0;
        }
        if (cmd == "download-auth") {
            if (argc != 3) throw std::runtime_error("download-auth requires <kv_file>");
            requireEuiccActive(uim);
            auto kv = readKvFile(argv[2]);
            Bytes s1 = b64Decode(kv.at("server_signed1_b64"));
            Bytes sig1 = b64Decode(kv.at("server_signature1_b64"));
            Bytes ci = b64Decode(kv.at("euicc_ci_pkid_b64"));
            Bytes cert = b64Decode(kv.at("server_cert_b64"));
            std::string matchId = kv["matching_id"];
            std::string imei = kv["imei"];
            if (imei.empty() && dms) {
                try {
                    auto ri = dms->call(0x0025);
                    if (!ri.error) {
                        auto& b = ri.get(0x11);
                        std::string s(b.begin(), b.end());
                        if (s.size() == 15) imei = s;
                    }
                } catch (...) {}
            }
            Bytes req = buildAuthenticateServerReq(s1, sig1, ci, cert, matchId, imei);
            IsdrSession sess(uim);
            Bytes resp = sess.es10xCommand(req);
            std::printf("{\"authenticate_server_response_b64\":\"%s\"}\n", b64Encode(resp).c_str());
            return 0;
        }
        if (cmd == "download-prepare") {
            if (argc != 3) throw std::runtime_error("download-prepare requires <kv_file>");
            requireEuiccActive(uim);
            auto kv = readKvFile(argv[2]);
            Bytes s2 = b64Decode(kv.at("smdp_signed2_b64"));
            Bytes sig2 = b64Decode(kv.at("smdp_signature2_b64"));
            Bytes cert = b64Decode(kv.at("smdp_cert_b64"));
            Bytes hashCc = kv.count("hash_cc_b64") && !kv["hash_cc_b64"].empty()
                               ? b64Decode(kv["hash_cc_b64"])
                               : Bytes{};
            Bytes req = buildPrepareDownloadReq(s2, sig2, hashCc, cert);
            IsdrSession sess(uim);
            Bytes resp = sess.es10xCommand(req);
            std::printf("{\"prepare_download_response_b64\":\"%s\"}\n", b64Encode(resp).c_str());
            return 0;
        }
        if (cmd == "download-load-bpp") {
            if (argc != 3) throw std::runtime_error("download-load-bpp requires <bpp_b64_file>");
            requireEuiccActive(uim);
            Bytes bpp = b64Decode(readWholeFile(argv[2]));
            auto segments = splitBoundProfilePackage(bpp);
            BppInstallResult finalRes;
            {
                IsdrSession sess(uim);
                for (const auto& seg : segments) {
                    Bytes resp = sess.es10xCommand(seg);
                    if (!resp.empty()) {
                        auto parsed = parseProfileInstallResult(resp);
                        if (parsed.hasResult) {
                            finalRes = parsed;
                            if (!parsed.ok) break;
                        }
                    }
                }
            }
            if (finalRes.hasResult && finalRes.ok) notifyRadioDaemon();
            std::printf("{\"ok\":%s,\"seq\":%llu,\"iccid\":\"%s\",\"bpp_command_id\":%d,\"error_reason\":%d,\"segments\":%zu}\n",
                        (finalRes.hasResult && finalRes.ok) ? "true" : "false",
                        static_cast<unsigned long long>(finalRes.seq),
                        jsonEsc(finalRes.iccid).c_str(),
                        finalRes.bppCommandId, finalRes.errorReason, segments.size());
            return (finalRes.hasResult && finalRes.ok) ? 0 : 1;
        }
        if (cmd == "cancel-session") {
            if (argc != 4) throw std::runtime_error("cancel-session requires <tx_id_hex> <reason>");
            requireEuiccActive(uim);
            Bytes tx = sq2::unhex(argv[2]);
            uint8_t reason = static_cast<uint8_t>(std::strtoul(argv[3], nullptr, 10));
            Bytes body = buildTlv(0x80, tx);
            Bytes rt = buildTlv(0x81, {reason});
            body.insert(body.end(), rt.begin(), rt.end());
            IsdrSession sess(uim);
            Bytes resp = sess.es10xCommand(buildTlv(0xBF41, body));
            std::printf("{\"cancel_session_response_b64\":\"%s\"}\n", b64Encode(resp).c_str());
            return 0;
        }
        throw std::runtime_error("unknown command: " + cmd);
    } catch (const std::exception& e) {
        std::fprintf(stderr, "spx-esim-cli: %s\n", e.what());
        return 1;
    }
}
