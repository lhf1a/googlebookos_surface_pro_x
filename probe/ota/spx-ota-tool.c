/* SPDX-License-Identifier: MIT
 * Zero-dependency OTA & internal-disk helper for Surface Pro X Googlebook OS:
 *   - capabilities
 *   - sha256 <path-or-minus>
 *   - slice-sha256 <path> <offset> <length>
 *   - detect <path-or-minus>
 *   - inspect-gpt <path-or-minus>
 *   - inspect-super-used <path-or-minus> <super_off> <super_len>
 *   - extract-stream <super_dst|-> <super_off> <super_len> <esp_dst|-> <esp_off> <esp_len> [super_write_len]
 *   - apply-delta <src_path> <src_offset> <src_bytes> <dst_path> <delta_path_or_minus>
 *   - assemble-super <target> <total_bytes> <expected_sha256> <off1> <file1> [...]
 *   - write-gpt-5part <target> <super_bytes> <meta_bytes> <misc_bytes> <esp_bytes> [total_bytes]
 *   - copy-verify <src> <dst> <bytes> [progress_file]
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/fs.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define IO_CHUNK (4 * 1024 * 1024)
#define DEFAULT_HASH_PROGRESS_MIN_BYTES (32u * 1024u * 1024u)

/* ---------- SHA-256 (FIPS 180-4) ---------- */

typedef struct {
    uint32_t state[8];
    uint64_t bitlen;
    uint8_t data[64];
    size_t datalen;
} sha256_ctx;

static const uint32_t K256[64] = {
    0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u,
    0x3956c25bu, 0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u,
    0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u,
    0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u,
    0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu,
    0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
    0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u,
    0xc6e00bf3u, 0xd5a79147u, 0x06ca6351u, 0x14292967u,
    0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u,
    0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
    0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u,
    0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
    0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u,
    0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu, 0x682e6ff3u,
    0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
    0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u
};

static inline uint32_t rotr32(uint32_t x, uint32_t n) {
    return (x >> n) | (x << (32u - n));
}

static void sha256_transform(sha256_ctx *ctx, const uint8_t block[64]) {
    uint32_t m[64];
    for (int i = 0; i < 16; ++i) {
        m[i] = ((uint32_t)block[i * 4] << 24) |
               ((uint32_t)block[i * 4 + 1] << 16) |
               ((uint32_t)block[i * 4 + 2] << 8) |
               ((uint32_t)block[i * 4 + 3]);
    }
    for (int i = 16; i < 64; ++i) {
        uint32_t s0 = rotr32(m[i - 15], 7) ^ rotr32(m[i - 15], 18) ^ (m[i - 15] >> 3);
        uint32_t s1 = rotr32(m[i - 2], 17) ^ rotr32(m[i - 2], 19) ^ (m[i - 2] >> 10);
        m[i] = m[i - 16] + s0 + m[i - 7] + s1;
    }
    uint32_t a = ctx->state[0], b = ctx->state[1], c = ctx->state[2], d = ctx->state[3];
    uint32_t e = ctx->state[4], f = ctx->state[5], g = ctx->state[6], h = ctx->state[7];
    for (int i = 0; i < 64; ++i) {
        uint32_t S1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
        uint32_t ch = (e & f) ^ ((~e) & g);
        uint32_t t1 = h + S1 + ch + K256[i] + m[i];
        uint32_t S0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
        uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
        uint32_t t2 = S0 + maj;
        h = g; g = f; f = e; e = d + t1;
        d = c; c = b; b = a; a = t1 + t2;
    }
    ctx->state[0] += a; ctx->state[1] += b; ctx->state[2] += c; ctx->state[3] += d;
    ctx->state[4] += e; ctx->state[5] += f; ctx->state[6] += g; ctx->state[7] += h;
}

static void sha256_init(sha256_ctx *ctx) {
    ctx->datalen = 0;
    ctx->bitlen = 0;
    ctx->state[0] = 0x6a09e667u; ctx->state[1] = 0xbb67ae85u;
    ctx->state[2] = 0x3c6ef372u; ctx->state[3] = 0xa54ff53au;
    ctx->state[4] = 0x510e527fu; ctx->state[5] = 0x9b05688cu;
    ctx->state[6] = 0x1f83d9abu; ctx->state[7] = 0x5be0cd19u;
}

static void sha256_update(sha256_ctx *ctx, const uint8_t *buf, size_t len) {
    size_t i = 0;
    if (ctx->datalen > 0) {
        size_t need = 64 - ctx->datalen;
        if (len < need) {
            memcpy(ctx->data + ctx->datalen, buf, len);
            ctx->datalen += len;
            return;
        }
        memcpy(ctx->data + ctx->datalen, buf, need);
        sha256_transform(ctx, ctx->data);
        ctx->bitlen += 512;
        ctx->datalen = 0;
        i += need;
    }
    while (i + 64 <= len) {
        sha256_transform(ctx, buf + i);
        ctx->bitlen += 512;
        i += 64;
    }
    if (i < len) {
        ctx->datalen = len - i;
        memcpy(ctx->data, buf + i, ctx->datalen);
    }
}

static void sha256_final_hex(sha256_ctx *ctx, char hex[65]) {
    size_t i = ctx->datalen;
    ctx->bitlen += (uint64_t)ctx->datalen * 8u;
    ctx->data[i++] = 0x80u;
    if (i > 56) {
        while (i < 64) ctx->data[i++] = 0;
        sha256_transform(ctx, ctx->data);
        i = 0;
    }
    while (i < 56) ctx->data[i++] = 0;
    for (int k = 0; k < 8; ++k) {
        ctx->data[56 + k] = (uint8_t)(ctx->bitlen >> (56 - k * 8));
    }
    sha256_transform(ctx, ctx->data);
    static const char digits[] = "0123456789abcdef";
    for (int k = 0; k < 8; ++k) {
        uint32_t w = ctx->state[k];
        hex[k * 8 + 0] = digits[(w >> 28) & 0xf];
        hex[k * 8 + 1] = digits[(w >> 24) & 0xf];
        hex[k * 8 + 2] = digits[(w >> 20) & 0xf];
        hex[k * 8 + 3] = digits[(w >> 16) & 0xf];
        hex[k * 8 + 4] = digits[(w >> 12) & 0xf];
        hex[k * 8 + 5] = digits[(w >> 8) & 0xf];
        hex[k * 8 + 6] = digits[(w >> 4) & 0xf];
        hex[k * 8 + 7] = digits[w & 0xf];
    }
    hex[64] = '\0';
}

/* ---------- CRC32 (IEEE 802.3) ---------- */

static uint32_t crc32_calc(const uint8_t *buf, size_t len) {
    uint32_t crc = 0xffffffffu;
    for (size_t i = 0; i < len; ++i) {
        crc ^= buf[i];
        for (int b = 0; b < 8; ++b) {
            if (crc & 1u) crc = (crc >> 1) ^ 0xedb88320u;
            else crc >>= 1;
        }
    }
    return ~crc;
}

static uint32_t le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t le64(const uint8_t *p) {
    return (uint64_t)le32(p) | ((uint64_t)le32(p + 4) << 32);
}

static ssize_t read_exact(int fd, uint8_t *buf, size_t len) {
    size_t got = 0;
    while (got < len) {
        ssize_t n = read(fd, buf + got, len - got);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) break;
        got += (size_t)n;
    }
    return (ssize_t)got;
}

static int write_all(int fd, const uint8_t *buf, size_t len) {
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = write(fd, buf + sent, len - sent);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        sent += (size_t)n;
    }
    return 0;
}

static int parse_u64(const char *s, uint64_t *out) {
    if (!s || !*s || *s == '-') return -1;
    char *end = NULL;
    errno = 0;
    unsigned long long v = strtoull(s, &end, 10);
    if (errno || !end || *end != '\0') return -1;
    *out = (uint64_t)v;
    return 0;
}

static int open_input(const char *path, bool *should_close) {
    if (strcmp(path, "-") == 0) {
        *should_close = false;
        return STDIN_FILENO;
    }
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        fprintf(stderr, "open %s: %s\n", path, strerror(errno));
        return -1;
    }
    *should_close = true;
    return fd;
}

/* ---------- Live Console Progress (optional via SPX_OTA_CONSOLE) ---------- */

typedef struct {
    int fd;
    bool is_chr;
    const char *label;
    uint64_t total;
    uint64_t start_ms;
    uint64_t last_draw_ms;
    int last_pct;
    bool drawn;
} console_progress;

static uint64_t now_monotonic_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)(ts.tv_nsec / 1000000L);
}

static void console_progress_init(console_progress *p, const char *label, uint64_t total, uint64_t min_bytes) {
    memset(p, 0, sizeof(*p));
    p->fd = -1;
    p->last_pct = -1;
    p->label = (label && *label) ? label : "Working";
    p->total = total;
    if (total == 0) return;

    const char *cpath = getenv("SPX_OTA_CONSOLE");
    if (!cpath || !*cpath) return;

    const char *min_env = getenv("SPX_OTA_PROGRESS_MIN_BYTES");
    if (min_env && *min_env) {
        uint64_t parsed = 0;
        if (parse_u64(min_env, &parsed) == 0) {
            min_bytes = parsed;
        }
    }
    if (total < min_bytes) return;

    int fd = open(cpath, O_WRONLY | O_APPEND | O_CLOEXEC);
    if (fd < 0) return;

    struct stat st;
    if (fstat(fd, &st) == 0) {
        p->is_chr = S_ISCHR(st.st_mode);
    }
    p->fd = fd;
    p->start_ms = now_monotonic_ms();
}

static void console_progress_draw(console_progress *p, uint64_t done, const char *suffix, bool force) {
    if (p->fd < 0 || p->total == 0) return;
    uint64_t clamped = done > p->total ? p->total : done;
    int pct = (int)((clamped * 100u) / p->total);
    uint64_t now = now_monotonic_ms();

    if (!force && p->drawn) {
        if (p->is_chr) {
            uint64_t since = (now >= p->last_draw_ms) ? (now - p->last_draw_ms) : 0;
            bool hit_end = (pct == 100 && p->last_pct != 100);
            bool pct_jump = (pct >= p->last_pct + 5 && since >= 150u);
            if (!hit_end && !pct_jump && since < 500u) return;
        } else {
            if ((pct / 25) == (p->last_pct / 25) && pct != 100) return;
        }
    }

    char bar[25];
    int filled = (pct * 24) / 100;
    if (filled < 0) filled = 0;
    if (filled > 24) filled = 24;
    for (int i = 0; i < 24; ++i) {
        bar[i] = (i < filled) ? '#' : '-';
    }
    bar[24] = '\0';

    char size_part[64];
    if (p->total >= 1048576u) {
        uint64_t done_mb = clamped / 1048576u;
        uint64_t total_mb = (p->total + 1048575u) / 1048576u;
        if (done_mb > total_mb) done_mb = total_mb;
        snprintf(size_part, sizeof(size_part), "%" PRIu64 "/%" PRIu64 " MiB", done_mb, total_mb);
    } else {
        uint64_t done_kb = clamped / 1024u;
        uint64_t total_kb = (p->total + 1023u) / 1024u;
        if (done_kb > total_kb) done_kb = total_kb;
        snprintf(size_part, sizeof(size_part), "%" PRIu64 "/%" PRIu64 " KiB", done_kb, total_kb);
    }

    char rate_part[32];
    rate_part[0] = '\0';
    uint64_t dt_ms = (now >= p->start_ms) ? (now - p->start_ms) : 0;
    if (dt_ms >= 100u && clamped > 0) {
        uint64_t rate_x10 = ((clamped / 1024u) * 10000u) / (1024u * dt_ms);
        snprintf(rate_part, sizeof(rate_part), " (%" PRIu64 ".%" PRIu64 " MiB/s)",
                 rate_x10 / 10u, rate_x10 % 10u);
    }

    char line[256];
    int n = 0;
    if (p->is_chr) {
        n = snprintf(line, sizeof(line), "\r  %-20s [%s] %3d%%  %s%s%s%s\033[K",
                     p->label, bar, pct, size_part, rate_part,
                     (suffix && *suffix) ? "  " : "",
                     (suffix && *suffix) ? suffix : "");
    } else {
        n = snprintf(line, sizeof(line), "  %-20s [%s] %3d%%  %s%s%s%s\n",
                     p->label, bar, pct, size_part, rate_part,
                     (suffix && *suffix) ? "  " : "",
                     (suffix && *suffix) ? suffix : "");
    }
    if (n > 0) {
        size_t wlen = (size_t)n < sizeof(line) ? (size_t)n : sizeof(line) - 1u;
        (void)write_all(p->fd, (const uint8_t *)line, wlen);
    }
    p->last_draw_ms = now;
    p->last_pct = pct;
    p->drawn = true;
}

static void console_progress_finish(console_progress *p, uint64_t done, const char *suffix) {
    if (p->fd < 0) return;
    console_progress_draw(p, done, suffix, true);
    if (p->is_chr && p->drawn) {
        const uint8_t nl = '\n';
        (void)write_all(p->fd, &nl, 1);
    }
    close(p->fd);
    p->fd = -1;
}

/* ---------- Subcommands ---------- */

static int cmd_sha256(const char *path) {
    bool close_fd = false;
    int fd = open_input(path, &close_fd);
    if (fd < 0) return 1;
    uint8_t *buf = malloc(IO_CHUNK);
    if (!buf) {
        if (close_fd) close(fd);
        return 1;
    }
    console_progress prog;
    memset(&prog, 0, sizeof(prog));
    prog.fd = -1;
    if (close_fd) {
        struct stat st;
        if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0) {
            const char *lbl = getenv("SPX_OTA_PROGRESS_LABEL");
            if (lbl && *lbl) {
                console_progress_init(&prog, lbl, (uint64_t)st.st_size, 0);
            } else {
                console_progress_init(&prog, "Verifying SHA-256", (uint64_t)st.st_size, DEFAULT_HASH_PROGRESS_MIN_BYTES);
            }
            console_progress_draw(&prog, 0, NULL, true);
        }
    }
    sha256_ctx ctx;
    sha256_init(&ctx);
    uint64_t done = 0;
    for (;;) {
        ssize_t n = read(fd, buf, IO_CHUNK);
        if (n < 0) {
            if (errno == EINTR) continue;
            fprintf(stderr, "read error: %s\n", strerror(errno));
            console_progress_finish(&prog, done, "FAILED");
            free(buf);
            if (close_fd) close(fd);
            return 1;
        }
        if (n == 0) break;
        sha256_update(&ctx, buf, (size_t)n);
        done += (uint64_t)n;
        console_progress_draw(&prog, done, NULL, false);
    }
    console_progress_finish(&prog, done, "done");
    free(buf);
    if (close_fd) close(fd);
    char hex[65];
    sha256_final_hex(&ctx, hex);
    puts(hex);
    return 0;
}

static int cmd_detect(const char *path) {
    bool close_fd = false;
    int fd = open_input(path, &close_fd);
    if (fd < 0) return 1;
    uint8_t hdr[1024];
    ssize_t n = read_exact(fd, hdr, sizeof(hdr));
    if (close_fd) close(fd);
    if (n < 2) {
        puts("unknown");
        return 0;
    }
    if (hdr[0] == 0x1fu && hdr[1] == 0x8bu) {
        puts("gzip");
        return 0;
    }
    if (n >= 520 && hdr[510] == 0x55u && hdr[511] == 0xaau &&
        memcmp(hdr + 512, "EFI PART", 8) == 0) {
        puts("full-img");
        return 0;
    }
    if (n >= 263 && memcmp(hdr + 257, "ustar", 5) == 0) {
        puts("tar");
        return 0;
    }
    puts("unknown");
    return 0;
}

static int cmd_inspect_gpt(const char *path) {
    bool close_fd = false;
    int fd = open_input(path, &close_fd);
    if (fd < 0) return 1;

    uint8_t head[1024];
    if (read_exact(fd, head, sizeof(head)) != (ssize_t)sizeof(head)) {
        fprintf(stderr, "short GPT header\n");
        if (close_fd) close(fd);
        return 1;
    }
    if (head[510] != 0x55u || head[511] != 0xaau) {
        fprintf(stderr, "missing protective MBR signature\n");
        if (close_fd) close(fd);
        return 1;
    }
    const uint8_t *gpt = head + 512;
    if (memcmp(gpt, "EFI PART", 8) != 0) {
        fprintf(stderr, "missing EFI PART signature\n");
        if (close_fd) close(fd);
        return 1;
    }
    uint32_t hdr_size = le32(gpt + 12);
    uint32_t hdr_crc = le32(gpt + 16);
    if (hdr_size < 92 || hdr_size > 512) {
        fprintf(stderr, "invalid GPT header size: %u\n", hdr_size);
        if (close_fd) close(fd);
        return 1;
    }
    uint8_t hdr_copy[512];
    memcpy(hdr_copy, gpt, hdr_size);
    memset(hdr_copy + 16, 0, 4);
    if (crc32_calc(hdr_copy, hdr_size) != hdr_crc) {
        fprintf(stderr, "GPT header CRC mismatch\n");
        if (close_fd) close(fd);
        return 1;
    }
    uint64_t entries_lba = le64(gpt + 72);
    uint32_t num_entries = le32(gpt + 80);
    uint32_t entry_size = le32(gpt + 84);
    uint32_t entries_crc = le32(gpt + 88);
    if (entries_lba < 2 || entry_size < 128 || entry_size > 512 ||
        num_entries == 0 || num_entries > 4096) {
        fprintf(stderr, "unsupported GPT entry table\n");
        if (close_fd) close(fd);
        return 1;
    }
    uint64_t skip = entries_lba * 512u - 1024u;
    uint8_t scratch[4096];
    while (skip > 0) {
        size_t chunk = skip > sizeof(scratch) ? sizeof(scratch) : (size_t)skip;
        if (read_exact(fd, scratch, chunk) != (ssize_t)chunk) {
            fprintf(stderr, "unexpected EOF before GPT entries\n");
            if (close_fd) close(fd);
            return 1;
        }
        skip -= chunk;
    }
    size_t table_bytes = (size_t)num_entries * (size_t)entry_size;
    uint8_t *table = malloc(table_bytes);
    if (!table) {
        if (close_fd) close(fd);
        return 1;
    }
    if (read_exact(fd, table, table_bytes) != (ssize_t)table_bytes) {
        fprintf(stderr, "short GPT entry table\n");
        free(table);
        if (close_fd) close(fd);
        return 1;
    }
    if (close_fd) close(fd);
    if (crc32_calc(table, table_bytes) != entries_crc) {
        fprintf(stderr, "GPT entries CRC mismatch\n");
        free(table);
        return 1;
    }
    for (uint32_t i = 0; i < num_entries; ++i) {
        const uint8_t *e = table + (size_t)i * entry_size;
        bool zero_type = true;
        for (int b = 0; b < 16; ++b) {
            if (e[b] != 0) { zero_type = false; break; }
        }
        if (zero_type) continue;
        uint64_t first_lba = le64(e + 32);
        uint64_t last_lba = le64(e + 40);
        if (last_lba < first_lba) continue;
        char name[40];
        size_t nlen = 0;
        for (int k = 0; k < 36; ++k) {
            uint16_t ch = (uint16_t)e[56 + k * 2] | ((uint16_t)e[56 + k * 2 + 1] << 8);
            if (ch == 0) break;
            if (ch < 32 || ch > 126 || ch == '\t') name[nlen++] = '_';
            else name[nlen++] = (char)ch;
        }
        name[nlen] = '\0';
        uint64_t offset = first_lba * 512u;
        uint64_t size = (last_lba - first_lba + 1u) * 512u;
        printf("%s\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64 "\n",
               name, offset, size, first_lba, last_lba);
    }
    free(table);
    return 0;
}

typedef struct {
    const char *label;
    const char *dst;
    uint64_t offset;
    uint64_t length;
    uint64_t write_len;
    int fd;
    sha256_ctx sha;
    bool active;
    bool done;
} region_target;

static int skip_bytes(int in_fd, uint8_t *buf, uint64_t count) {
    while (count > 0) {
        size_t want = count > IO_CHUNK ? IO_CHUNK : (size_t)count;
        ssize_t n = read(in_fd, buf, want);
        if (n < 0) {
            if (errno == EINTR) continue;
            fprintf(stderr, "stream read error: %s\n", strerror(errno));
            return -1;
        }
        if (n == 0) {
            fprintf(stderr, "unexpected EOF while skipping stream\n");
            return -1;
        }
        count -= (uint64_t)n;
    }
    return 0;
}

static size_t find_first_nonzero(const uint8_t *buf, size_t len) {
    size_t i = 0;
    while (i + sizeof(uint64_t) <= len) {
        uint64_t w;
        memcpy(&w, buf + i, sizeof(w));
        if (w != 0u) break;
        i += sizeof(uint64_t);
    }
    while (i < len) {
        if (buf[i] != 0u) return i;
        ++i;
    }
    return len;
}

static size_t find_last_nonzero_end(const uint8_t *buf, size_t len) {
    size_t i = len;
    while (i >= sizeof(uint64_t)) {
        uint64_t w;
        memcpy(&w, buf + i - sizeof(uint64_t), sizeof(w));
        if (w != 0u) break;
        i -= sizeof(uint64_t);
    }
    while (i > 0) {
        if (buf[i - 1] != 0u) return i;
        --i;
    }
    return 0;
}

static int cmd_inspect_super_used(int argc, char **argv) {
    if (argc != 5) {
        fprintf(stderr, "usage: spx-ota-tool inspect-super-used <path-or-minus> <super_off> <super_len>\n");
        return 2;
    }
    uint64_t super_off = 0, super_len = 0;
    if (parse_u64(argv[3], &super_off) != 0 || parse_u64(argv[4], &super_len) != 0 || super_len == 0) {
        fprintf(stderr, "invalid super offset or length\n");
        return 2;
    }
    bool close_fd = false;
    int fd = open_input(argv[2], &close_fd);
    if (fd < 0) return 1;

    uint8_t *buf = malloc(IO_CHUNK);
    if (!buf) {
        if (close_fd) close(fd);
        return 1;
    }

    if (super_off > 0) {
        bool seek_ok = false;
        if (close_fd && lseek(fd, (off_t)super_off, SEEK_SET) == (off_t)super_off) {
            seek_ok = true;
        }
        if (!seek_ok && skip_bytes(fd, buf, super_off) != 0) {
            free(buf);
            if (close_fd) close(fd);
            return 1;
        }
    }

    console_progress prog;
    console_progress_init(&prog, "Checking super tail", super_len, 0);
    console_progress_draw(&prog, 0, NULL, true);

    uint64_t pos = 0;
    uint64_t max_nz_end = 0;
    while (pos < super_len) {
        uint64_t rem = super_len - pos;
        size_t want = rem > IO_CHUNK ? IO_CHUNK : (size_t)rem;
        ssize_t n = read(fd, buf, want);
        if (n < 0) {
            if (errno == EINTR) continue;
            fprintf(stderr, "read error while inspecting super: %s\n", strerror(errno));
            console_progress_finish(&prog, pos, "FAILED");
            free(buf);
            if (close_fd) close(fd);
            return 1;
        }
        if (n == 0) {
            fprintf(stderr, "unexpected EOF while inspecting super at %" PRIu64 "/%" PRIu64 "\n", pos, super_len);
            console_progress_finish(&prog, pos, "FAILED");
            free(buf);
            if (close_fd) close(fd);
            return 1;
        }
        size_t nz_end = find_last_nonzero_end(buf, (size_t)n);
        if (nz_end > 0) {
            max_nz_end = pos + (uint64_t)nz_end;
        }
        pos += (uint64_t)n;
        console_progress_draw(&prog, pos, NULL, false);
    }
    console_progress_finish(&prog, pos, "done");

    free(buf);
    if (close_fd) close(fd);

    uint64_t used_aligned = 0;
    if (max_nz_end > 0) {
        const uint64_t MiB = 1048576u;
        used_aligned = ((max_nz_end + MiB - 1u) / MiB) * MiB;
        if (used_aligned > super_len) used_aligned = super_len;
    }
    printf("SUPER_TOTAL_BYTES=%" PRIu64 "\n", super_len);
    printf("SUPER_NONZERO_END=%" PRIu64 "\n", max_nz_end);
    printf("SUPER_USED_BYTES=%" PRIu64 "\n", used_aligned);
    printf("SUPER_TAIL_ZERO_BYTES=%" PRIu64 "\n", super_len - used_aligned);
    return 0;
}

static int copy_region_stream(int in_fd, uint8_t *buf, region_target *t) {
    uint64_t left = t->length;
    uint64_t done = 0;
    int last_pct = -1;
    console_progress prog;
    const char *prog_label = (strcmp(t->label, "SUPER") == 0) ? "Writing SUPER" : "Extracting ESP";
    console_progress_init(&prog, prog_label, t->length, 0);
    console_progress_draw(&prog, 0, NULL, true);
    while (left > 0) {
        size_t want = left > IO_CHUNK ? IO_CHUNK : (size_t)left;
        ssize_t n = read(in_fd, buf, want);
        if (n < 0) {
            if (errno == EINTR) continue;
            fprintf(stderr, "read error for %s: %s\n", t->label, strerror(errno));
            console_progress_finish(&prog, done, "FAILED");
            return -1;
        }
        if (n == 0) {
            fprintf(stderr, "unexpected EOF while writing %s\n", t->label);
            console_progress_finish(&prog, done, "FAILED");
            return -1;
        }
        size_t chunk_len = (size_t)n;
        size_t write_part = 0;
        if (done < t->write_len) {
            uint64_t write_rem = t->write_len - done;
            write_part = write_rem < (uint64_t)chunk_len ? (size_t)write_rem : chunk_len;
            if (write_all(t->fd, buf, write_part) != 0) {
                fprintf(stderr, "write error for %s (%s): %s\n", t->label, t->dst, strerror(errno));
                console_progress_finish(&prog, done, "FAILED");
                return -1;
            }
            sha256_update(&t->sha, buf, write_part);
        }
        if (write_part < chunk_len) {
            size_t tail_len = chunk_len - write_part;
            size_t nz = find_first_nonzero(buf + write_part, tail_len);
            if (nz < tail_len) {
                fprintf(stderr, "non-zero byte in truncated %s tail at offset %" PRIu64 "\n",
                        t->label, done + (uint64_t)write_part + (uint64_t)nz);
                console_progress_finish(&prog, done, "FAILED");
                return -1;
            }
        }
        left -= (uint64_t)chunk_len;
        done += (uint64_t)chunk_len;
        console_progress_draw(&prog, done, NULL, false);
        int pct = (int)((done * 100u) / t->length);
        if (pct / 10 != last_pct / 10 || pct == 100) {
            last_pct = pct;
            fprintf(stderr, "OTA_STREAM %s %d%% (%" PRIu64 "/%" PRIu64 ")\n",
                    t->label, pct, done, t->length);
        }
    }
    console_progress_draw(&prog, done, "syncing...", true);
    if (fsync(t->fd) != 0) {
        fprintf(stderr, "fsync error for %s: %s\n", t->label, strerror(errno));
        console_progress_finish(&prog, done, "FAILED");
        return -1;
    }
    console_progress_finish(&prog, done, "done");
    t->done = true;
    return 0;
}

static int open_output_target(const char *path) {
    struct stat st;
    if (stat(path, &st) == 0 && S_ISBLK(st.st_mode)) {
        return open(path, O_WRONLY | O_CLOEXEC);
    }
    return open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
}

static int cmd_extract_stream(int argc, char **argv) {
    if (argc != 8 && argc != 9) {
        fprintf(stderr, "usage: spx-ota-tool extract-stream <super_dst|-> <super_off> <super_len> <esp_dst|-> <esp_off> <esp_len> [super_write_len]\n");
        return 2;
    }
    region_target targets[2];
    memset(targets, 0, sizeof(targets));
    targets[0].label = "SUPER";
    targets[0].dst = argv[2];
    targets[1].label = "ESP";
    targets[1].dst = argv[5];

    if (parse_u64(argv[3], &targets[0].offset) != 0 ||
        parse_u64(argv[4], &targets[0].length) != 0 ||
        parse_u64(argv[6], &targets[1].offset) != 0 ||
        parse_u64(argv[7], &targets[1].length) != 0) {
        fprintf(stderr, "invalid numeric offset/length\n");
        return 2;
    }
    targets[0].write_len = targets[0].length;
    targets[1].write_len = targets[1].length;
    if (argc == 9) {
        if (parse_u64(argv[8], &targets[0].write_len) != 0 ||
            targets[0].write_len == 0 ||
            targets[0].write_len > targets[0].length) {
            fprintf(stderr, "invalid super_write_len\n");
            return 2;
        }
    }
    targets[0].active = strcmp(targets[0].dst, "-") != 0 && targets[0].length > 0;
    targets[1].active = strcmp(targets[1].dst, "-") != 0 && targets[1].length > 0;
    if (!targets[0].active && !targets[1].active) {
        fprintf(stderr, "at least one active target required\n");
        return 2;
    }
    if (targets[0].active && targets[1].active) {
        uint64_t a0 = targets[0].offset, a1 = a0 + targets[0].length;
        uint64_t b0 = targets[1].offset, b1 = b0 + targets[1].length;
        if (a1 < a0 || b1 < b0 || (a0 < b1 && b0 < a1)) {
            fprintf(stderr, "overlapping target regions\n");
            return 2;
        }
    }

    int order[2] = {0, 1};
    if (targets[1].active && (!targets[0].active || targets[1].offset < targets[0].offset)) {
        order[0] = 1;
        order[1] = 0;
    }

    targets[0].fd = -1;
    targets[1].fd = -1;
    for (int i = 0; i < 2; ++i) {
        if (!targets[i].active) continue;
        targets[i].fd = open_output_target(targets[i].dst);
        if (targets[i].fd < 0) {
            fprintf(stderr, "open %s: %s\n", targets[i].dst, strerror(errno));
            if (targets[0].fd >= 0) close(targets[0].fd);
            if (targets[1].fd >= 0) close(targets[1].fd);
            return 1;
        }
        struct stat dst_st;
        if (fstat(targets[i].fd, &dst_st) == 0 && S_ISBLK(dst_st.st_mode)) {
            uint64_t blk_sz = 0;
            if (ioctl(targets[i].fd, BLKGETSIZE64, &blk_sz) == 0 && blk_sz < targets[i].write_len) {
                fprintf(stderr, "%s block device too small: %" PRIu64 " < %" PRIu64 "\n",
                        targets[i].label, blk_sz, targets[i].write_len);
                if (targets[0].fd >= 0) close(targets[0].fd);
                if (targets[1].fd >= 0) close(targets[1].fd);
                return 1;
            }
        }
        sha256_init(&targets[i].sha);
    }

    uint8_t *buf = malloc(IO_CHUNK);
    if (!buf) {
        if (targets[0].fd >= 0) close(targets[0].fd);
        if (targets[1].fd >= 0) close(targets[1].fd);
        return 1;
    }

    uint64_t pos = 0;
    int rc = 0;
    for (int k = 0; k < 2; ++k) {
        region_target *t = &targets[order[k]];
        if (!t->active) continue;
        if (t->offset < pos) {
            fprintf(stderr, "non-monotonic stream offset\n");
            rc = 1;
            break;
        }
        if (t->offset > pos) {
            if (skip_bytes(STDIN_FILENO, buf, t->offset - pos) != 0) {
                rc = 1;
                break;
            }
            pos = t->offset;
        }
        if (copy_region_stream(STDIN_FILENO, buf, t) != 0) {
            rc = 1;
            break;
        }
        pos += t->length;
    }

    free(buf);
    for (int i = 0; i < 2; ++i) {
        if (targets[i].fd >= 0 && close(targets[i].fd) != 0) rc = 1;
    }
    if (rc != 0) return 1;

    for (int i = 0; i < 2; ++i) {
        if (!targets[i].active) continue;
        char hex[65];
        sha256_final_hex(&targets[i].sha, hex);
        printf("%s_SHA256=%s\n", targets[i].label, hex);
        printf("%s_BYTES=%" PRIu64 "\n", targets[i].label, targets[i].write_len);
        if (targets[i].write_len < targets[i].length) {
            printf("%s_SOURCE_BYTES=%" PRIu64 "\n", targets[i].label, targets[i].length);
            printf("%s_TAIL_ZERO_VERIFIED=1\n", targets[i].label);
        }
    }
    return 0;
}

static void put_le32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xffu);
    p[1] = (uint8_t)((v >> 8) & 0xffu);
    p[2] = (uint8_t)((v >> 16) & 0xffu);
    p[3] = (uint8_t)((v >> 24) & 0xffu);
}

static void put_le64(uint8_t *p, uint64_t v) {
    put_le32(p, (uint32_t)(v & 0xffffffffu));
    put_le32(p + 4, (uint32_t)(v >> 32));
}

static int pwrite_all(int fd, const uint8_t *buf, size_t len, uint64_t offset) {
    size_t done = 0;
    while (done < len) {
        ssize_t n = pwrite(fd, buf + done, len - done, (off_t)(offset + done));
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        done += (size_t)n;
    }
    return 0;
}

static int zero_region(int fd, uint64_t offset, uint64_t len) {
    uint8_t *zeros = calloc(1, 1024 * 1024);
    if (!zeros) return -1;
    uint64_t done = 0;
    while (done < len) {
        size_t chunk = (len - done) > (1024u * 1024u) ? (1024u * 1024u) : (size_t)(len - done);
        if (pwrite_all(fd, zeros, chunk, offset + done) != 0) {
            free(zeros);
            return -1;
        }
        done += chunk;
    }
    free(zeros);
    return 0;
}

static int random_uuid_le(uint8_t out[16]) {
    int fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        fprintf(stderr, "open /dev/urandom: %s\n", strerror(errno));
        return -1;
    }
    ssize_t n = read_exact(fd, out, 16);
    close(fd);
    if (n != 16) {
        fprintf(stderr, "short read from /dev/urandom\n");
        return -1;
    }
    /* RFC 4122 version 4 UUID in GPT mixed-endian layout */
    out[7] = (uint8_t)((out[7] & 0x0fu) | 0x40u);
    out[8] = (uint8_t)((out[8] & 0x3fu) | 0x80u);
    return 0;
}

static uint64_t align_up_u64(uint64_t val, uint64_t align) {
    return ((val + align - 1u) / align) * align;
}

static void write_progress_atomic(const char *path, const char *stage, int pct, const char *detail) {
    if (!path || !*path || strcmp(path, "-") == 0) return;
    size_t plen = strlen(path);
    char *tmp = malloc(plen + 16);
    if (!tmp) return;
    snprintf(tmp, plen + 16, "%s.tmp", path);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) {
        free(tmp);
        return;
    }
    (void)fchmod(fd, 0644);
    char buf[256];
    int len = snprintf(buf, sizeof(buf), "stage=%s\npercent=%d\ndetail=%s\n",
                       stage, pct, detail ? detail : "");
    if (len > 0 && (size_t)len < sizeof(buf)) {
        (void)write_all(fd, (const uint8_t *)buf, (size_t)len);
    }
    close(fd);
    (void)rename(tmp, path);
    free(tmp);
}

static int cmd_write_gpt_5part(int argc, char **argv) {
    if (argc != 7 && argc != 8) {
        fprintf(stderr, "usage: spx-ota-tool write-gpt-5part <target> <super_bytes> <meta_bytes> <misc_bytes> <esp_bytes> [total_bytes]\n");
        return 2;
    }
    const char *target = argv[2];
    uint64_t super_bytes = 0, meta_bytes = 0, misc_bytes = 0, esp_bytes = 0, total_override = 0;
    if (parse_u64(argv[3], &super_bytes) != 0 ||
        parse_u64(argv[4], &meta_bytes) != 0 ||
        parse_u64(argv[5], &misc_bytes) != 0 ||
        parse_u64(argv[6], &esp_bytes) != 0) {
        fprintf(stderr, "invalid partition sizes\n");
        return 2;
    }
    if (argc == 8 && parse_u64(argv[7], &total_override) != 0) {
        fprintf(stderr, "invalid total_bytes\n");
        return 2;
    }

    const uint64_t MiB = 1048576u;
    const uint64_t GiB = 1073741824u;
    if (super_bytes == 0 || meta_bytes == 0 || misc_bytes == 0 || esp_bytes == 0 ||
        (super_bytes % MiB) != 0 || (meta_bytes % MiB) != 0 ||
        (misc_bytes % MiB) != 0 || (esp_bytes % MiB) != 0) {
        fprintf(stderr, "all fixed partition sizes must be non-zero and 1 MiB aligned\n");
        return 2;
    }
    if (esp_bytes < 768u * MiB) {
        fprintf(stderr, "SQ2PROBE ESP must be at least 768 MiB\n");
        return 2;
    }

    int fd = open(target, O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        fprintf(stderr, "open %s: %s\n", target, strerror(errno));
        return 1;
    }
    struct stat st;
    if (fstat(fd, &st) != 0) {
        fprintf(stderr, "fstat %s: %s\n", target, strerror(errno));
        close(fd);
        return 1;
    }

    bool is_blk = S_ISBLK(st.st_mode);
    uint64_t actual_bytes = 0;
    if (is_blk) {
        int ssz = 0;
        if (ioctl(fd, BLKSSZGET, &ssz) != 0 || ssz != 512) {
            fprintf(stderr, "unsupported logical sector size (%d) on %s\n", ssz, target);
            close(fd);
            return 1;
        }
        if (ioctl(fd, BLKGETSIZE64, &actual_bytes) != 0) {
            fprintf(stderr, "BLKGETSIZE64 failed on %s: %s\n", target, strerror(errno));
            close(fd);
            return 1;
        }
    } else if (S_ISREG(st.st_mode)) {
        actual_bytes = (uint64_t)st.st_size;
    } else {
        fprintf(stderr, "unsupported target type: %s\n", target);
        close(fd);
        return 1;
    }

    uint64_t total_bytes = (total_override > 0) ? total_override : actual_bytes;
    if (total_bytes > actual_bytes || total_bytes < 2u * GiB || (total_bytes % 512u) != 0) {
        fprintf(stderr, "invalid target size %" PRIu64 " (actual %" PRIu64 ")\n", total_bytes, actual_bytes);
        close(fd);
        return 1;
    }

    uint64_t total_sectors = total_bytes / 512u;
    uint64_t last_usable_lba = total_sectors - 34u;
    uint64_t usable_end_bytes = (total_sectors - 33u) * 512u;

    typedef struct {
        const char *name;
        uint32_t index;
        uint64_t offset;
        uint64_t bytes;
        bool is_esp;
    } part_spec;

    part_spec parts[5];
    uint64_t cursor = MiB;
    parts[0] = (part_spec){"super", 1, cursor, super_bytes, false};
    cursor = align_up_u64(cursor + super_bytes, MiB);
    parts[1] = (part_spec){"metadata", 2, cursor, meta_bytes, false};
    cursor = align_up_u64(cursor + meta_bytes, MiB);
    parts[2] = (part_spec){"misc", 3, cursor, misc_bytes, false};
    cursor = align_up_u64(cursor + misc_bytes, MiB);
    parts[3] = (part_spec){"SQ2PROBE", 4, cursor, esp_bytes, true};
    cursor = align_up_u64(cursor + esp_bytes, MiB);

    if (cursor >= usable_end_bytes) {
        fprintf(stderr, "target disk too small for fixed partitions\n");
        close(fd);
        return 1;
    }
    uint64_t data_bytes = ((usable_end_bytes - cursor) / 4096u) * 4096u;
    if (data_bytes < GiB) {
        fprintf(stderr, "target disk too small for fresh userdata (%" PRIu64 " bytes < 1 GiB)\n", data_bytes);
        close(fd);
        return 1;
    }
    parts[4] = (part_spec){"userdata", 5, cursor, data_bytes, false};

    /* GUIDs in GPT little-endian layout (matches disk_image.py) */
    static const uint8_t esp_guid[16] = {
        0x28, 0x73, 0x2a, 0xc1, 0x1f, 0xf8, 0xd2, 0x11,
        0xba, 0x4b, 0x00, 0xa0, 0xc9, 0x3e, 0xc9, 0x3b
    };
    static const uint8_t linux_guid[16] = {
        0xaf, 0x3d, 0xc6, 0x0f, 0x83, 0x84, 0x72, 0x47,
        0x8e, 0x79, 0x3d, 0x69, 0xd8, 0x47, 0x7d, 0xe4
    };

    const uint32_t entry_count = 128u;
    const uint32_t entry_size = 128u;
    uint8_t *table = calloc(entry_count, entry_size);
    if (!table) {
        close(fd);
        return 1;
    }

    for (int i = 0; i < 5; ++i) {
        uint8_t *e = table + (size_t)(parts[i].index - 1u) * entry_size;
        memcpy(e, parts[i].is_esp ? esp_guid : linux_guid, 16);
        if (random_uuid_le(e + 16) != 0) {
            free(table);
            close(fd);
            return 1;
        }
        uint64_t first_lba = parts[i].offset / 512u;
        uint64_t last_lba = (parts[i].offset + parts[i].bytes) / 512u - 1u;
        put_le64(e + 32, first_lba);
        put_le64(e + 40, last_lba);
        size_t nlen = strlen(parts[i].name);
        for (size_t k = 0; k < nlen && k < 36; ++k) {
            e[56 + k * 2] = (uint8_t)parts[i].name[k];
            e[56 + k * 2 + 1] = 0;
        }
    }

    uint8_t disk_guid[16];
    if (random_uuid_le(disk_guid) != 0) {
        free(table);
        close(fd);
        return 1;
    }
    uint32_t table_crc = crc32_calc(table, (size_t)entry_count * entry_size);

    uint8_t hdr_primary[512], hdr_backup[512];
    memset(hdr_primary, 0, sizeof(hdr_primary));
    memcpy(hdr_primary, "EFI PART", 8);
    put_le32(hdr_primary + 8, 0x00010000u);
    put_le32(hdr_primary + 12, 92u);
    put_le64(hdr_primary + 24, 1u);
    put_le64(hdr_primary + 32, total_sectors - 1u);
    put_le64(hdr_primary + 40, 34u);
    put_le64(hdr_primary + 48, last_usable_lba);
    memcpy(hdr_primary + 56, disk_guid, 16);
    put_le64(hdr_primary + 72, 2u);
    put_le32(hdr_primary + 80, entry_count);
    put_le32(hdr_primary + 84, entry_size);
    put_le32(hdr_primary + 88, table_crc);
    put_le32(hdr_primary + 16, crc32_calc(hdr_primary, 92u));

    memset(hdr_backup, 0, sizeof(hdr_backup));
    memcpy(hdr_backup, "EFI PART", 8);
    put_le32(hdr_backup + 8, 0x00010000u);
    put_le32(hdr_backup + 12, 92u);
    put_le64(hdr_backup + 24, total_sectors - 1u);
    put_le64(hdr_backup + 32, 1u);
    put_le64(hdr_backup + 40, 34u);
    put_le64(hdr_backup + 48, last_usable_lba);
    memcpy(hdr_backup + 56, disk_guid, 16);
    put_le64(hdr_backup + 72, total_sectors - 33u);
    put_le32(hdr_backup + 80, entry_count);
    put_le32(hdr_backup + 84, entry_size);
    put_le32(hdr_backup + 88, table_crc);
    put_le32(hdr_backup + 16, crc32_calc(hdr_backup, 92u));

    uint8_t mbr[512];
    memset(mbr, 0, sizeof(mbr));
    mbr[446 + 1] = 0x00u;
    mbr[446 + 2] = 0x02u;
    mbr[446 + 3] = 0x00u;
    mbr[446 + 4] = 0xeeu;
    mbr[446 + 5] = 0xffu;
    mbr[446 + 6] = 0xffu;
    mbr[446 + 7] = 0xffu;
    put_le32(mbr + 446 + 8, 1u);
    uint64_t mbr_secs = total_sectors - 1u;
    put_le32(mbr + 446 + 12, mbr_secs > 0xffffffffu ? 0xffffffffu : (uint32_t)mbr_secs);
    mbr[510] = 0x55u;
    mbr[511] = 0xaau;

    int rc = 0;
    /* Wipe stale signatures in metadata, misc (full), SQ2PROBE, and userdata heads */
    if (zero_region(fd, parts[1].offset, parts[1].bytes < MiB ? parts[1].bytes : MiB) != 0 ||
        zero_region(fd, parts[2].offset, parts[2].bytes) != 0 ||
        zero_region(fd, parts[3].offset, parts[3].bytes < MiB ? parts[3].bytes : MiB) != 0 ||
        zero_region(fd, parts[4].offset, parts[4].bytes < MiB ? parts[4].bytes : MiB) != 0) {
        fprintf(stderr, "failed to zero fresh partition headers on %s: %s\n", target, strerror(errno));
        rc = 1;
    }

    if (rc == 0) {
        size_t tbytes = (size_t)entry_count * entry_size;
        if (pwrite_all(fd, mbr, sizeof(mbr), 0) != 0 ||
            pwrite_all(fd, hdr_primary, sizeof(hdr_primary), 512u) != 0 ||
            pwrite_all(fd, table, tbytes, 1024u) != 0 ||
            pwrite_all(fd, table, tbytes, (total_sectors - 33u) * 512u) != 0 ||
            pwrite_all(fd, hdr_backup, sizeof(hdr_backup), (total_sectors - 1u) * 512u) != 0) {
            fprintf(stderr, "failed writing GPT to %s: %s\n", target, strerror(errno));
            rc = 1;
        }
    }

    free(table);
    if (rc == 0 && fsync(fd) != 0) {
        fprintf(stderr, "fsync %s: %s\n", target, strerror(errno));
        rc = 1;
    }
    if (rc == 0 && is_blk) {
        (void)ioctl(fd, BLKRRPART, 0);
    }
    if (close(fd) != 0) rc = 1;
    if (rc != 0) return 1;

    for (int i = 0; i < 5; ++i) {
        uint64_t first_lba = parts[i].offset / 512u;
        uint64_t last_lba = (parts[i].offset + parts[i].bytes) / 512u - 1u;
        printf("%s\t%u\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64 "\t%" PRIu64 "\n",
               parts[i].name, parts[i].index, parts[i].offset, parts[i].bytes, first_lba, last_lba);
    }
    return 0;
}

static int cmd_copy_verify(int argc, char **argv) {
    if (argc != 5 && argc != 6) {
        fprintf(stderr, "usage: spx-ota-tool copy-verify <src> <dst> <bytes> [progress_file]\n");
        return 2;
    }
    const char *src_path = argv[2];
    const char *dst_path = argv[3];
    uint64_t total_bytes = 0;
    if (parse_u64(argv[4], &total_bytes) != 0 || total_bytes == 0) {
        fprintf(stderr, "invalid byte length\n");
        return 2;
    }
    const char *prog_path = (argc == 6) ? argv[5] : NULL;

    int src_fd = open(src_path, O_RDONLY | O_CLOEXEC);
    if (src_fd < 0) {
        fprintf(stderr, "open %s: %s\n", src_path, strerror(errno));
        return 1;
    }
    struct stat dst_st;
    int dst_fd;
    bool dst_is_blk = false;
    if (stat(dst_path, &dst_st) == 0) {
        dst_is_blk = S_ISBLK(dst_st.st_mode);
        dst_fd = open(dst_path, O_RDWR | O_CLOEXEC);
    } else {
        dst_fd = open(dst_path, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
    }
    if (dst_fd < 0) {
        fprintf(stderr, "open %s: %s\n", dst_path, strerror(errno));
        close(src_fd);
        return 1;
    }

    uint8_t *buf = malloc(IO_CHUNK);
    if (!buf) {
        close(src_fd);
        close(dst_fd);
        return 1;
    }

    sha256_ctx src_sha;
    sha256_init(&src_sha);
    uint64_t done = 0;
    int last_pct = -1;
    uint64_t total_mb = (total_bytes + 1048575u) / 1048576u;

    while (done < total_bytes) {
        size_t want = (total_bytes - done) > IO_CHUNK ? IO_CHUNK : (size_t)(total_bytes - done);
        ssize_t n = read_exact(src_fd, buf, want);
        if (n != (ssize_t)want) {
            fprintf(stderr, "short read on %s at %" PRIu64 ": %s\n", src_path, done,
                    n < 0 ? strerror(errno) : "EOF");
            free(buf);
            close(src_fd);
            close(dst_fd);
            return 1;
        }
        if (write_all(dst_fd, buf, (size_t)n) != 0) {
            fprintf(stderr, "write error on %s at %" PRIu64 ": %s\n", dst_path, done, strerror(errno));
            free(buf);
            close(src_fd);
            close(dst_fd);
            return 1;
        }
        sha256_update(&src_sha, buf, (size_t)n);
        done += (uint64_t)n;
        int pct = 15 + (int)((done * 49u) / total_bytes);
        if (pct != last_pct) {
            last_pct = pct;
            char detail[64];
            snprintf(detail, sizeof(detail), "%" PRIu64 "/%" PRIu64 " MiB",
                     done / 1048576u, total_mb);
            write_progress_atomic(prog_path, "copying_super", pct, detail);
        }
    }
    close(src_fd);

    if (fsync(dst_fd) != 0) {
        fprintf(stderr, "fsync error on %s: %s\n", dst_path, strerror(errno));
        free(buf);
        close(dst_fd);
        return 1;
    }

    /* Drop caches so readback verifies actual persisted blocks */
    if (dst_is_blk) {
        (void)ioctl(dst_fd, BLKFLSBUF, 0);
    }
    (void)posix_fadvise(dst_fd, 0, (off_t)total_bytes, POSIX_FADV_DONTNEED);
    if (lseek(dst_fd, 0, SEEK_SET) != 0) {
        fprintf(stderr, "lseek error on %s: %s\n", dst_path, strerror(errno));
        free(buf);
        close(dst_fd);
        return 1;
    }

    sha256_ctx dst_sha;
    sha256_init(&dst_sha);
    done = 0;
    last_pct = -1;
    while (done < total_bytes) {
        size_t want = (total_bytes - done) > IO_CHUNK ? IO_CHUNK : (size_t)(total_bytes - done);
        ssize_t n = read_exact(dst_fd, buf, want);
        if (n != (ssize_t)want) {
            fprintf(stderr, "short readback on %s at %" PRIu64 ": %s\n", dst_path, done,
                    n < 0 ? strerror(errno) : "EOF");
            free(buf);
            close(dst_fd);
            return 1;
        }
        sha256_update(&dst_sha, buf, (size_t)n);
        done += (uint64_t)n;
        int pct = 65 + (int)((done * 17u) / total_bytes);
        if (pct != last_pct) {
            last_pct = pct;
            char detail[64];
            snprintf(detail, sizeof(detail), "%" PRIu64 "/%" PRIu64 " MiB",
                     done / 1048576u, total_mb);
            write_progress_atomic(prog_path, "verifying_super", pct, detail);
        }
    }

    free(buf);
    if (close(dst_fd) != 0) {
        fprintf(stderr, "close error on %s: %s\n", dst_path, strerror(errno));
        return 1;
    }

    char src_hex[65], dst_hex[65];
    sha256_final_hex(&src_sha, src_hex);
    sha256_final_hex(&dst_sha, dst_hex);
    if (strcmp(src_hex, dst_hex) != 0) {
        fprintf(stderr, "SUPER_VERIFY_MISMATCH src=%s dst=%s\n", src_hex, dst_hex);
        return 1;
    }

    printf("SUPER_SHA256=%s\n", dst_hex);
    printf("SUPER_BYTES=%" PRIu64 "\n", total_bytes);
    printf("SUPER_VERIFIED=1\n");
    return 0;
}

static int pread_exact(int fd, uint8_t *buf, size_t len, uint64_t offset) {
    size_t got = 0;
    while (got < len) {
        ssize_t n = pread(fd, buf + got, len - got, (off_t)(offset + got));
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) return -1;
        got += (size_t)n;
    }
    return 0;
}

static void sha256_bytes_to_hex(const uint8_t raw[32], char hex[65]) {
    static const char digits[] = "0123456789abcdef";
    for (int i = 0; i < 32; ++i) {
        hex[i * 2] = digits[(raw[i] >> 4) & 0xf];
        hex[i * 2 + 1] = digits[raw[i] & 0xf];
    }
    hex[64] = '\0';
}

static int hash_fd_region(int fd, uint64_t offset, uint64_t length, uint8_t *buf, char hex[65],
                          console_progress *prog) {
    sha256_ctx ctx;
    sha256_init(&ctx);
    uint64_t done = 0;
    if (prog) console_progress_draw(prog, 0, NULL, true);
    while (done < length) {
        size_t want = (length - done) > IO_CHUNK ? IO_CHUNK : (size_t)(length - done);
        if (pread_exact(fd, buf, want, offset + done) != 0) {
            if (prog) console_progress_finish(prog, done, "FAILED");
            return -1;
        }
        sha256_update(&ctx, buf, want);
        done += want;
        if (prog) console_progress_draw(prog, done, NULL, false);
    }
    if (prog) console_progress_finish(prog, done, "done");
    sha256_final_hex(&ctx, hex);
    return 0;
}

static int cmd_capabilities(void) {
    puts("sha256");
    puts("slice-sha256");
    puts("extract-slice");
    puts("detect");
    puts("inspect-gpt");
    puts("inspect-super-used");
    puts("extract-stream");
    puts("extract-stream-zero-tail");
    puts("apply-delta");
    puts("assemble-super");
    puts("write-gpt-5part");
    puts("copy-verify");
    puts("console-progress");
    return 0;
}

static int cmd_extract_slice(int argc, char **argv) {
    if (argc != 6) {
        fprintf(stderr, "usage: spx-ota-tool extract-slice <src_path> <offset> <length> <dst_path>\n");
        return 2;
    }
    const char *src_path = argv[2];
    const char *dst_path = argv[5];
    uint64_t offset = 0, length = 0;
    if (parse_u64(argv[3], &offset) != 0 || parse_u64(argv[4], &length) != 0 || length == 0) {
        fprintf(stderr, "invalid offset or length\n");
        return 2;
    }
    if (offset > UINT64_MAX - length) {
        fprintf(stderr, "offset + length overflow\n");
        return 2;
    }
    int src_fd = open(src_path, O_RDONLY | O_CLOEXEC);
    if (src_fd < 0) {
        fprintf(stderr, "open %s: %s\n", src_path, strerror(errno));
        return 1;
    }
    struct stat st;
    uint64_t max_bytes = 0;
    if (fstat(src_fd, &st) == 0) {
        if (S_ISBLK(st.st_mode)) {
            if (ioctl(src_fd, BLKGETSIZE64, &max_bytes) != 0) max_bytes = 0;
        } else if (S_ISREG(st.st_mode)) {
            max_bytes = (uint64_t)st.st_size;
        }
    }
    if (max_bytes > 0 && offset + length > max_bytes) {
        fprintf(stderr, "slice out of bounds: %" PRIu64 "+%" PRIu64 " > %" PRIu64 "\n",
                offset, length, max_bytes);
        close(src_fd);
        return 1;
    }
    int dst_fd = open(dst_path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (dst_fd < 0) {
        fprintf(stderr, "open %s: %s\n", dst_path, strerror(errno));
        close(src_fd);
        return 1;
    }
    uint8_t *buf = malloc(IO_CHUNK);
    if (!buf) {
        close(src_fd);
        close(dst_fd);
        (void)unlink(dst_path);
        return 1;
    }
    console_progress prog;
    const char *lbl = getenv("SPX_OTA_PROGRESS_LABEL");
    if (lbl && *lbl) {
        console_progress_init(&prog, lbl, length, 0);
    } else {
        console_progress_init(&prog, "Extracting slice", length, DEFAULT_HASH_PROGRESS_MIN_BYTES);
    }
    console_progress_draw(&prog, 0, NULL, true);

    sha256_ctx ctx;
    sha256_init(&ctx);
    uint64_t done = 0;
    int rc = 0;
    while (done < length) {
        size_t want = (length - done) > IO_CHUNK ? IO_CHUNK : (size_t)(length - done);
        if (pread_exact(src_fd, buf, want, offset + done) != 0) {
            fprintf(stderr, "short read extracting %s at %" PRIu64 "+%" PRIu64 "\n",
                    src_path, offset, length);
            rc = 1;
            break;
        }
        if (write_all(dst_fd, buf, want) != 0) {
            fprintf(stderr, "write %s failed: %s\n", dst_path, strerror(errno));
            rc = 1;
            break;
        }
        sha256_update(&ctx, buf, want);
        done += want;
        console_progress_draw(&prog, done, NULL, false);
    }
    if (rc == 0 && fsync(dst_fd) != 0) {
        fprintf(stderr, "fsync %s: %s\n", dst_path, strerror(errno));
        rc = 1;
    }
    console_progress_finish(&prog, done, rc == 0 ? "done" : "FAILED");
    free(buf);
    close(src_fd);
    if (close(dst_fd) != 0) rc = 1;
    if (rc != 0) {
        (void)unlink(dst_path);
        return 1;
    }
    char hex[65];
    sha256_final_hex(&ctx, hex);
    printf("SLICE_SHA256=%s\n", hex);
    printf("SLICE_BYTES=%" PRIu64 "\n", length);
    return 0;
}

static int cmd_slice_sha256(int argc, char **argv) {
    if (argc != 5) {
        fprintf(stderr, "usage: spx-ota-tool slice-sha256 <path> <offset> <length>\n");
        return 2;
    }
    uint64_t offset = 0, length = 0;
    if (parse_u64(argv[3], &offset) != 0 || parse_u64(argv[4], &length) != 0) {
        fprintf(stderr, "invalid offset or length\n");
        return 2;
    }
    int fd = open(argv[2], O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        fprintf(stderr, "open %s: %s\n", argv[2], strerror(errno));
        return 1;
    }
    uint8_t *buf = malloc(IO_CHUNK);
    if (!buf) {
        close(fd);
        return 1;
    }
    console_progress prog;
    const char *lbl = getenv("SPX_OTA_PROGRESS_LABEL");
    if (lbl && *lbl) {
        console_progress_init(&prog, lbl, length, 0);
    } else {
        console_progress_init(&prog, "Verifying slice", length, DEFAULT_HASH_PROGRESS_MIN_BYTES);
    }
    char hex[65];
    int rc = hash_fd_region(fd, offset, length, buf, hex, &prog);
    free(buf);
    close(fd);
    if (rc != 0) {
        fprintf(stderr, "short read hashing %s at %" PRIu64 "+%" PRIu64 "\n", argv[2], offset, length);
        return 1;
    }
    puts(hex);
    return 0;
}

/* SPXDLT01 header (92 bytes):
 *   [0..8)   magic = "SPXDLT01"
 *   [8..12)  block_size (le32, must be 4096)
 *   [12..20) src_bytes (le64)
 *   [20..52) src_sha256 (32 raw bytes)
 *   [52..60) dst_bytes (le64)
 *   [60..92) dst_sha256 (32 raw bytes)
 * Opcodes:
 *   0x00 EOF
 *   0x01 COPY:    src_block_idx (le32), block_count (le32)
 *   0x02 ZERO:    block_count (le32)
 *   0x03 LITERAL: byte_len (le32), raw_bytes[byte_len]
 */
static int cmd_apply_delta(int argc, char **argv) {
    if (argc != 7) {
        fprintf(stderr, "usage: spx-ota-tool apply-delta <src_path> <src_offset> <src_bytes> <dst_path> <delta_path_or_minus>\n");
        return 2;
    }
    const char *src_path = argv[2];
    uint64_t src_offset = 0, src_bytes = 0;
    if (parse_u64(argv[3], &src_offset) != 0 || parse_u64(argv[4], &src_bytes) != 0) {
        fprintf(stderr, "invalid src_offset or src_bytes\n");
        return 2;
    }
    const char *dst_path = argv[5];
    const char *delta_path = argv[6];

    bool close_delta = false;
    int delta_fd = open_input(delta_path, &close_delta);
    if (delta_fd < 0) return 1;

    uint8_t hdr[92];
    if (read_exact(delta_fd, hdr, sizeof(hdr)) != (ssize_t)sizeof(hdr)) {
        fprintf(stderr, "short SPXDLT01 header\n");
        if (close_delta) close(delta_fd);
        return 1;
    }
    if (memcmp(hdr, "SPXDLT01", 8) != 0) {
        fprintf(stderr, "invalid delta magic (expected SPXDLT01)\n");
        if (close_delta) close(delta_fd);
        return 1;
    }
    uint32_t block_size = le32(hdr + 8);
    uint64_t hdr_src_bytes = le64(hdr + 12);
    uint64_t hdr_dst_bytes = le64(hdr + 52);
    if (block_size != 4096u || hdr_dst_bytes == 0 || hdr_src_bytes != src_bytes) {
        fprintf(stderr, "delta header mismatch: block=%u src=%" PRIu64 " (cli %" PRIu64 ") dst=%" PRIu64 "\n",
                block_size, hdr_src_bytes, src_bytes, hdr_dst_bytes);
        if (close_delta) close(delta_fd);
        return 1;
    }
    char expected_src_hex[65], expected_dst_hex[65];
    sha256_bytes_to_hex(hdr + 20, expected_src_hex);
    sha256_bytes_to_hex(hdr + 60, expected_dst_hex);

    int src_fd = open(src_path, O_RDONLY | O_CLOEXEC);
    if (src_fd < 0) {
        fprintf(stderr, "open %s: %s\n", src_path, strerror(errno));
        if (close_delta) close(delta_fd);
        return 1;
    }

    uint8_t *buf = malloc(IO_CHUNK);
    uint8_t *zeros = calloc(1, 1024u * 1024u);
    if (!buf || !zeros) {
        free(buf);
        free(zeros);
        close(src_fd);
        if (close_delta) close(delta_fd);
        return 1;
    }

    /* Verify source slice SHA-256 before writing any destination bytes. */
    char actual_src_hex[65];
    if (hash_fd_region(src_fd, src_offset, src_bytes, buf, actual_src_hex, NULL) != 0) {
        fprintf(stderr, "failed reading source slice %s@%" PRIu64 "+%" PRIu64 "\n", src_path, src_offset, src_bytes);
        free(buf);
        free(zeros);
        close(src_fd);
        if (close_delta) close(delta_fd);
        return 1;
    }
    if (strcmp(actual_src_hex, expected_src_hex) != 0) {
        fprintf(stderr, "DELTA_SRC_SHA256_MISMATCH expected=%s actual=%s\n", expected_src_hex, actual_src_hex);
        free(buf);
        free(zeros);
        close(src_fd);
        if (close_delta) close(delta_fd);
        return 1;
    }

    int dst_fd = open(dst_path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (dst_fd < 0) {
        fprintf(stderr, "open %s: %s\n", dst_path, strerror(errno));
        free(buf);
        free(zeros);
        close(src_fd);
        if (close_delta) close(delta_fd);
        return 1;
    }

    sha256_ctx dst_sha;
    sha256_init(&dst_sha);
    uint64_t written = 0;
    bool saw_eof = false;
    int rc = 0;
    console_progress delta_prog;
    const char *delta_lbl = getenv("SPX_OTA_PROGRESS_LABEL");
    console_progress_init(&delta_prog, (delta_lbl && *delta_lbl) ? delta_lbl : "Patching slice", hdr_dst_bytes, 0);
    console_progress_draw(&delta_prog, 0, NULL, true);

    while (rc == 0) {
        uint8_t op = 0;
        ssize_t n = read_exact(delta_fd, &op, 1);
        if (n != 1) {
            fprintf(stderr, "unexpected EOF reading delta opcode\n");
            rc = 1;
            break;
        }
        if (op == 0x00u) {
            saw_eof = true;
            break;
        } else if (op == 0x01u) {
            uint8_t args_buf[8];
            if (read_exact(delta_fd, args_buf, 8) != 8) {
                fprintf(stderr, "truncated COPY opcode\n");
                rc = 1;
                break;
            }
            uint64_t blk_idx = (uint64_t)le32(args_buf);
            uint64_t blk_cnt = (uint64_t)le32(args_buf + 4);
            uint64_t rel_off = blk_idx * (uint64_t)block_size;
            uint64_t copy_len = blk_cnt * (uint64_t)block_size;
            if (blk_cnt == 0 || rel_off > src_bytes || copy_len > src_bytes - rel_off ||
                copy_len > hdr_dst_bytes - written) {
                fprintf(stderr, "COPY out of bounds: idx=%" PRIu64 " cnt=%" PRIu64 "\n", blk_idx, blk_cnt);
                rc = 1;
                break;
            }
            uint64_t rem = copy_len;
            uint64_t cur_off = src_offset + rel_off;
            while (rem > 0) {
                size_t chunk = rem > IO_CHUNK ? IO_CHUNK : (size_t)rem;
                if (pread_exact(src_fd, buf, chunk, cur_off) != 0) {
                    fprintf(stderr, "source pread failed at %" PRIu64 "\n", cur_off);
                    rc = 1;
                    break;
                }
                if (write_all(dst_fd, buf, chunk) != 0) {
                    fprintf(stderr, "dst write failed: %s\n", strerror(errno));
                    rc = 1;
                    break;
                }
                sha256_update(&dst_sha, buf, chunk);
                cur_off += chunk;
                rem -= chunk;
                written += chunk;
                console_progress_draw(&delta_prog, written, NULL, false);
            }
        } else if (op == 0x02u) {
            uint8_t args_buf[4];
            if (read_exact(delta_fd, args_buf, 4) != 4) {
                fprintf(stderr, "truncated ZERO opcode\n");
                rc = 1;
                break;
            }
            uint64_t blk_cnt = (uint64_t)le32(args_buf);
            uint64_t zero_len = blk_cnt * (uint64_t)block_size;
            if (blk_cnt == 0 || zero_len > hdr_dst_bytes - written) {
                fprintf(stderr, "ZERO out of bounds: cnt=%" PRIu64 "\n", blk_cnt);
                rc = 1;
                break;
            }
            uint64_t rem = zero_len;
            while (rem > 0) {
                size_t chunk = rem > (1024u * 1024u) ? (1024u * 1024u) : (size_t)rem;
                if (write_all(dst_fd, zeros, chunk) != 0) {
                    fprintf(stderr, "dst zero write failed: %s\n", strerror(errno));
                    rc = 1;
                    break;
                }
                sha256_update(&dst_sha, zeros, chunk);
                rem -= chunk;
                written += chunk;
                console_progress_draw(&delta_prog, written, NULL, false);
            }
        } else if (op == 0x03u) {
            uint8_t args_buf[4];
            if (read_exact(delta_fd, args_buf, 4) != 4) {
                fprintf(stderr, "truncated LITERAL opcode\n");
                rc = 1;
                break;
            }
            uint64_t lit_len = (uint64_t)le32(args_buf);
            if (lit_len == 0 || lit_len > hdr_dst_bytes - written) {
                fprintf(stderr, "LITERAL out of bounds: len=%" PRIu64 "\n", lit_len);
                rc = 1;
                break;
            }
            uint64_t rem = lit_len;
            while (rem > 0) {
                size_t chunk = rem > IO_CHUNK ? IO_CHUNK : (size_t)rem;
                if (read_exact(delta_fd, buf, chunk) != (ssize_t)chunk) {
                    fprintf(stderr, "short read in LITERAL payload\n");
                    rc = 1;
                    break;
                }
                if (write_all(dst_fd, buf, chunk) != 0) {
                    fprintf(stderr, "dst literal write failed: %s\n", strerror(errno));
                    rc = 1;
                    break;
                }
                sha256_update(&dst_sha, buf, chunk);
                rem -= chunk;
                written += chunk;
                console_progress_draw(&delta_prog, written, NULL, false);
            }
        } else {
            fprintf(stderr, "unknown delta opcode: 0x%02x\n", op);
            rc = 1;
            break;
        }
    }

    if (rc == 0) {
        console_progress_draw(&delta_prog, written, "syncing...", true);
    }
    if (rc == 0 && fsync(dst_fd) != 0) {
        fprintf(stderr, "fsync %s: %s\n", dst_path, strerror(errno));
        rc = 1;
    }
    console_progress_finish(&delta_prog, written, (rc == 0 && saw_eof && written == hdr_dst_bytes) ? "done" : "FAILED");
    if (close(dst_fd) != 0) rc = 1;
    close(src_fd);
    if (close_delta) close(delta_fd);
    free(buf);
    free(zeros);

    if (rc != 0 || !saw_eof || written != hdr_dst_bytes) {
        fprintf(stderr, "delta reconstruction incomplete: written=%" PRIu64 " expected=%" PRIu64 "\n",
                written, hdr_dst_bytes);
        (void)unlink(dst_path);
        return 1;
    }
    char actual_dst_hex[65];
    sha256_final_hex(&dst_sha, actual_dst_hex);
    if (strcmp(actual_dst_hex, expected_dst_hex) != 0) {
        fprintf(stderr, "DELTA_DST_SHA256_MISMATCH expected=%s actual=%s\n", expected_dst_hex, actual_dst_hex);
        (void)unlink(dst_path);
        return 1;
    }
    printf("DELTA_DST_SHA256=%s\n", actual_dst_hex);
    printf("DELTA_DST_BYTES=%" PRIu64 "\n", written);
    printf("DELTA_VERIFIED=1\n");
    return 0;
}

typedef struct {
    uint64_t offset;
    uint64_t bytes;
    const char *path;
} super_slice_input;

static int cmp_slice_input(const void *a, const void *b) {
    const super_slice_input *sa = (const super_slice_input *)a;
    const super_slice_input *sb = (const super_slice_input *)b;
    if (sa->offset < sb->offset) return -1;
    if (sa->offset > sb->offset) return 1;
    return 0;
}

static int cmd_assemble_super(int argc, char **argv) {
    if (argc < 7 || ((argc - 5) % 2) != 0) {
        fprintf(stderr, "usage: spx-ota-tool assemble-super <target> <total_bytes> <expected_sha256> <off1> <file1> [...]\n");
        return 2;
    }
    const char *target_path = argv[2];
    uint64_t total_bytes = 0;
    if (parse_u64(argv[3], &total_bytes) != 0 || total_bytes == 0) {
        fprintf(stderr, "invalid total_bytes\n");
        return 2;
    }
    const char *expected_sha = argv[4];
    if (strlen(expected_sha) != 64) {
        fprintf(stderr, "invalid expected_sha256\n");
        return 2;
    }

    int count = (argc - 5) / 2;
    super_slice_input *slices = calloc((size_t)count, sizeof(super_slice_input));
    if (!slices) return 1;

    for (int i = 0; i < count; ++i) {
        if (parse_u64(argv[5 + i * 2], &slices[i].offset) != 0) {
            fprintf(stderr, "invalid slice offset: %s\n", argv[5 + i * 2]);
            free(slices);
            return 2;
        }
        slices[i].path = argv[5 + i * 2 + 1];
        struct stat st;
        if (stat(slices[i].path, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size <= 0) {
            fprintf(stderr, "invalid slice file: %s\n", slices[i].path);
            free(slices);
            return 1;
        }
        slices[i].bytes = (uint64_t)st.st_size;
    }
    qsort(slices, (size_t)count, sizeof(super_slice_input), cmp_slice_input);
    uint64_t cursor_check = 0;
    for (int i = 0; i < count; ++i) {
        if (slices[i].offset < cursor_check || slices[i].bytes > total_bytes ||
            slices[i].offset > total_bytes - slices[i].bytes) {
            fprintf(stderr, "overlapping or out-of-bounds slice: %s\n", slices[i].path);
            free(slices);
            return 2;
        }
        cursor_check = slices[i].offset + slices[i].bytes;
    }

    struct stat dst_st;
    bool dst_is_blk = false;
    int dst_fd = -1;
    if (stat(target_path, &dst_st) == 0) {
        dst_is_blk = S_ISBLK(dst_st.st_mode);
        dst_fd = open(target_path, O_RDWR | O_CLOEXEC);
    } else {
        dst_fd = open(target_path, O_RDWR | O_CREAT | O_CLOEXEC, 0600);
    }
    if (dst_fd < 0) {
        fprintf(stderr, "open %s: %s\n", target_path, strerror(errno));
        free(slices);
        return 1;
    }
    if (dst_is_blk) {
        uint64_t blk_sz = 0;
        if (ioctl(dst_fd, BLKGETSIZE64, &blk_sz) != 0 || blk_sz < total_bytes) {
            fprintf(stderr, "target block device too small: %" PRIu64 " < %" PRIu64 "\n", blk_sz, total_bytes);
            close(dst_fd);
            free(slices);
            return 1;
        }
    }

    uint8_t *buf = malloc(IO_CHUNK);
    uint8_t *zeros = calloc(1, 1024u * 1024u);
    if (!buf || !zeros) {
        free(buf);
        free(zeros);
        close(dst_fd);
        free(slices);
        return 1;
    }

    sha256_ctx wr_sha;
    sha256_init(&wr_sha);
    uint64_t pos = 0;
    int rc = 0;
    console_progress wr_prog;
    console_progress_init(&wr_prog, "Writing SUPER", total_bytes, 0);
    console_progress_draw(&wr_prog, 0, NULL, true);

    for (int i = 0; i < count && rc == 0; ++i) {
        while (pos < slices[i].offset && rc == 0) {
            uint64_t gap = slices[i].offset - pos;
            size_t chunk = gap > (1024u * 1024u) ? (1024u * 1024u) : (size_t)gap;
            if (write_all(dst_fd, zeros, chunk) != 0) {
                fprintf(stderr, "write gap failed: %s\n", strerror(errno));
                rc = 1;
                break;
            }
            sha256_update(&wr_sha, zeros, chunk);
            pos += chunk;
            console_progress_draw(&wr_prog, pos, NULL, false);
        }
        int sfd = open(slices[i].path, O_RDONLY | O_CLOEXEC);
        if (sfd < 0) {
            fprintf(stderr, "open slice %s: %s\n", slices[i].path, strerror(errno));
            rc = 1;
            break;
        }
        uint64_t rem = slices[i].bytes;
        while (rem > 0 && rc == 0) {
            size_t chunk = rem > IO_CHUNK ? IO_CHUNK : (size_t)rem;
            if (read_exact(sfd, buf, chunk) != (ssize_t)chunk) {
                fprintf(stderr, "short read on slice %s\n", slices[i].path);
                rc = 1;
                break;
            }
            if (write_all(dst_fd, buf, chunk) != 0) {
                fprintf(stderr, "write slice %s failed: %s\n", slices[i].path, strerror(errno));
                rc = 1;
                break;
            }
            sha256_update(&wr_sha, buf, chunk);
            rem -= chunk;
            pos += chunk;
            console_progress_draw(&wr_prog, pos, NULL, false);
        }
        close(sfd);
    }

    while (pos < total_bytes && rc == 0) {
        uint64_t tail = total_bytes - pos;
        size_t chunk = tail > (1024u * 1024u) ? (1024u * 1024u) : (size_t)tail;
        if (write_all(dst_fd, zeros, chunk) != 0) {
            fprintf(stderr, "write tail failed: %s\n", strerror(errno));
            rc = 1;
            break;
        }
        sha256_update(&wr_sha, zeros, chunk);
        pos += chunk;
        console_progress_draw(&wr_prog, pos, NULL, false);
    }

    if (rc == 0) {
        console_progress_draw(&wr_prog, pos, "syncing...", true);
    }
    if (rc == 0 && fsync(dst_fd) != 0) {
        fprintf(stderr, "fsync %s: %s\n", target_path, strerror(errno));
        rc = 1;
    }
    console_progress_finish(&wr_prog, pos, rc == 0 ? "done" : "FAILED");

    char wr_hex[65], rb_hex[65];
    sha256_final_hex(&wr_sha, wr_hex);
    if (rc == 0 && strcmp(wr_hex, expected_sha) != 0) {
        fprintf(stderr, "SUPER_WRITE_SHA256_MISMATCH expected=%s written=%s\n", expected_sha, wr_hex);
        rc = 1;
    }

    if (rc == 0) {
        if (dst_is_blk) {
            (void)ioctl(dst_fd, BLKFLSBUF, 0);
        }
        (void)posix_fadvise(dst_fd, 0, (off_t)total_bytes, POSIX_FADV_DONTNEED);
        console_progress rb_prog;
        console_progress_init(&rb_prog, "Verifying SUPER", total_bytes, 0);
        if (hash_fd_region(dst_fd, 0, total_bytes, buf, rb_hex, &rb_prog) != 0) {
            fprintf(stderr, "super readback failed\n");
            rc = 1;
        } else if (strcmp(rb_hex, expected_sha) != 0) {
            fprintf(stderr, "SUPER_READBACK_SHA256_MISMATCH expected=%s readback=%s\n", expected_sha, rb_hex);
            rc = 1;
        }
    }

    free(buf);
    free(zeros);
    free(slices);
    if (close(dst_fd) != 0) rc = 1;
    if (rc != 0) return 1;

    printf("SUPER_SHA256=%s\n", rb_hex);
    printf("SUPER_BYTES=%" PRIu64 "\n", total_bytes);
    printf("SUPER_VERIFIED=1\n");
    return 0;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: spx-ota-tool <capabilities|sha256|slice-sha256|extract-slice|detect|inspect-gpt|inspect-super-used|extract-stream|apply-delta|assemble-super|write-gpt-5part|copy-verify> ...\n");
        return 2;
    }
    if (strcmp(argv[1], "capabilities") == 0 && argc == 2) {
        return cmd_capabilities();
    }
    if (strcmp(argv[1], "sha256") == 0 && argc == 3) {
        return cmd_sha256(argv[2]);
    }
    if (strcmp(argv[1], "slice-sha256") == 0) {
        return cmd_slice_sha256(argc, argv);
    }
    if (strcmp(argv[1], "extract-slice") == 0) {
        return cmd_extract_slice(argc, argv);
    }
    if (strcmp(argv[1], "detect") == 0 && argc == 3) {
        return cmd_detect(argv[2]);
    }
    if (strcmp(argv[1], "inspect-gpt") == 0 && argc == 3) {
        return cmd_inspect_gpt(argv[2]);
    }
    if (strcmp(argv[1], "inspect-super-used") == 0) {
        return cmd_inspect_super_used(argc, argv);
    }
    if (strcmp(argv[1], "extract-stream") == 0) {
        return cmd_extract_stream(argc, argv);
    }
    if (strcmp(argv[1], "apply-delta") == 0) {
        return cmd_apply_delta(argc, argv);
    }
    if (strcmp(argv[1], "assemble-super") == 0) {
        return cmd_assemble_super(argc, argv);
    }
    if (strcmp(argv[1], "write-gpt-5part") == 0) {
        return cmd_write_gpt_5part(argc, argv);
    }
    if (strcmp(argv[1], "copy-verify") == 0) {
        return cmd_copy_verify(argc, argv);
    }
    fprintf(stderr, "unknown command or bad arguments: %s\n", argv[1]);
    return 2;
}
