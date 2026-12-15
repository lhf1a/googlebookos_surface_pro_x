// SPX single-modem hardware selector. All profile APDUs belong to Android's LPA.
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

static unsigned activeSlot(const std::vector<sq2::PhysicalSlot>& slots) {
    unsigned active = 0;
    for (size_t i=0; i<slots.size(); ++i) {
        if (slots[i].slotStatus != 1) continue;
        if (active || slots[i].logicalSlot != 1) return 0;
        active = unsigned(i+1);
    }
    return active;
}

static bool selectable(const std::vector<sq2::PhysicalSlot>& slots, unsigned target) {
    return slots.size()==2 && activeSlot(slots)!=0 && !slots[0].isEuicc && slots[1].isEuicc
        && (target==1 || target==2) && slots[target-1].cardStatus==2;
}

static void printStatusJson(QmiClient& uim, QmiClient* dms, unsigned expected=0) {
    auto slots = sq2::slotsStatus(uim.call(0x0047));
    unsigned activePhys = activeSlot(slots);
    if (expected && activePhys != expected) throw std::runtime_error("UIM switch unconfirmed");
    int euiccSlot = 0;
    std::string euiccEid;
    for (size_t i = 0; i < slots.size(); ++i) {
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

    std::printf("{\"active_physical_slot\":%u,\"euicc_slot\":%d,\"euicc_eid\":\"%s\","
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

static int selftest() {
    std::vector<sq2::PhysicalSlot> slots(2);
    slots[0].slotStatus=1;
    slots[0].logicalSlot=slots[1].logicalSlot=1;
    slots[1].isEuicc=true;
    slots[1].cardStatus=2;
    if (activeSlot(slots)!=1 || !selectable(slots,2) || selectable(slots,1)) return 1;
    slots[1].slotStatus=1;
    if (activeSlot(slots)!=0 || selectable(slots,2)) return 1;
    slots[0].slotStatus=0;
    slots[0].cardStatus=2;
    if (activeSlot(slots)!=2 || !selectable(slots,1) || selectable(slots,3)) return 1;
    puts("PASS spx-esim-cli selftest: single active slot, presence and bounds");
    return 0;
}
} // namespace esim

int main(int argc, char** argv) {
    using namespace esim;
    if (argc==2 && std::string(argv[1])=="selftest") return selftest();
    unsigned target=0;
    if (argc==3 && std::string(argv[1])=="switch-slot" &&
        (std::string(argv[2])=="1" || std::string(argv[2])=="2")) {
        target=unsigned(argv[2][0]-'0');
    } else if (argc!=2 || std::string(argv[1])!="status") {
        std::fprintf(stderr,"Usage: spx-esim-cli status | switch-slot <1|2>\n");
        return 2;
    }
    try {
        auto svcs=discoverQrtr();
        if (!svcs.count(11)) throw std::runtime_error("QMI UIM unavailable");
        QmiClient uim(svcs[11].first,svcs[11].second);
        std::unique_ptr<QmiClient> dms;
        if (svcs.count(2)) dms.reset(new QmiClient(svcs[2].first,svcs[2].second));
        if (target) {
            auto slots=sq2::slotsStatus(uim.call(0x47));
            if (!selectable(slots,target)) throw std::runtime_error("SIM slot unavailable");
            if (activeSlot(slots)!=target) {
                if (uim.call(0x46,sq2::switchSlotRequest(1,target)).error)
                    throw std::runtime_error("UIM switch rejected");
                for (int i=0;i<20;++i) {
                    usleep(200000);
                    if (activeSlot(sq2::slotsStatus(uim.call(0x47)))==target) break;
                }
                notifyRadioDaemon();
            }
        }
        printStatusJson(uim,dms.get(),target);
        return 0;
    } catch (const std::exception& e) {
        std::fprintf(stderr,"%s\n",e.what());
        return 1;
    }
}
