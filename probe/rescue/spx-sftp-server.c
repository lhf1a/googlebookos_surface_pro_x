/*
 * Surface Pro X Rescue & SSH SFTP v3 Server (/usr/libexec/sftp-server)
 *
 * Self-contained, zero-dependency static POSIX C implementation of SFTP v3
 * (draft-ietf-secsh-filexfer-02) plus OpenSSH extensions (posix-rename,
 * hardlink, fsync, statvfs, fstatvfs, limits) for Dropbear SSH subsystem use.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

/* SFTP v3 packet types */
#define SSH_FXP_INIT           1
#define SSH_FXP_VERSION        2
#define SSH_FXP_OPEN           3
#define SSH_FXP_CLOSE          4
#define SSH_FXP_READ           5
#define SSH_FXP_WRITE          6
#define SSH_FXP_LSTAT          7
#define SSH_FXP_FSTAT          8
#define SSH_FXP_SETSTAT        9
#define SSH_FXP_FSETSTAT       10
#define SSH_FXP_OPENDIR        11
#define SSH_FXP_READDIR        12
#define SSH_FXP_REMOVE         13
#define SSH_FXP_MKDIR          14
#define SSH_FXP_RMDIR          15
#define SSH_FXP_REALPATH       16
#define SSH_FXP_STAT           17
#define SSH_FXP_RENAME         18
#define SSH_FXP_READLINK       19
#define SSH_FXP_SYMLINK        20
#define SSH_FXP_STATUS         101
#define SSH_FXP_HANDLE         102
#define SSH_FXP_DATA           103
#define SSH_FXP_NAME           104
#define SSH_FXP_ATTRS          105
#define SSH_FXP_EXTENDED       200
#define SSH_FXP_EXTENDED_REPLY 201

/* SFTP v3 status codes */
#define SSH_FX_OK                0
#define SSH_FX_EOF               1
#define SSH_FX_NO_SUCH_FILE      2
#define SSH_FX_PERMISSION_DENIED 3
#define SSH_FX_FAILURE           4
#define SSH_FX_BAD_MESSAGE       5
#define SSH_FX_OP_UNSUPPORTED    8

/* Open flags */
#define SSH_FXF_READ   0x00000001u
#define SSH_FXF_WRITE  0x00000002u
#define SSH_FXF_APPEND 0x00000004u
#define SSH_FXF_CREAT  0x00000008u
#define SSH_FXF_TRUNC  0x00000010u
#define SSH_FXF_EXCL   0x00000020u

/* Attribute flags */
#define SSH_FILEXFER_ATTR_SIZE        0x00000001u
#define SSH_FILEXFER_ATTR_UIDGID      0x00000002u
#define SSH_FILEXFER_ATTR_PERMISSIONS 0x00000004u
#define SSH_FILEXFER_ATTR_ACMODTIME   0x00000008u
#define SSH_FILEXFER_ATTR_EXTENDED    0x80000000u

/* OpenSSH statvfs extension flags */
#define SSH_FXE_STATVFS_ST_RDONLY 0x1ULL
#define SSH_FXE_STATVFS_ST_NOSUID 0x2ULL

#define SFTP_VERSION          3u
#define SFTP_MAX_PACKET_LEN   (512u * 1024u)
#define SFTP_MAX_READ_LEN     (256u * 1024u)
#define SFTP_MAX_WRITE_LEN    (256u * 1024u)
#define SFTP_MAX_HANDLES      256u
#define SFTP_READDIR_BATCH    64u

typedef struct {
    uint32_t flags;
    uint64_t size;
    uint32_t uid;
    uint32_t gid;
    uint32_t perm;
    uint32_t atime;
    uint32_t mtime;
} sftp_attr_t;

typedef struct {
    bool in_use;
    bool is_dir;
    bool append;
    int fd;
    DIR *dir;
    char *path;
    uint32_t gen;
} handle_t;

static handle_t g_handles[SFTP_MAX_HANDLES];
static uint32_t g_next_gen = 1;

/* ---------------- Raw I/O ---------------- */

static int read_exact(int fd, void *buf, size_t len) {
    uint8_t *p = (uint8_t *)buf;
    size_t got = 0;
    while (got < len) {
        ssize_t n = read(fd, p + got, len - got);
        if (n == 0) return got == 0 ? 0 : -1;
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        got += (size_t)n;
    }
    return 1;
}

static bool write_all(int fd, const void *buf, size_t len) {
    const uint8_t *p = (const uint8_t *)buf;
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = write(fd, p + sent, len - sent);
        if (n < 0) {
            if (errno == EINTR) continue;
            return false;
        }
        if (n == 0) return false;
        sent += (size_t)n;
    }
    return true;
}

/* ---------------- Big-endian wire buffers ---------------- */

static uint32_t load_be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) |
           ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) |
           (uint32_t)p[3];
}

static uint64_t load_be64(const uint8_t *p) {
    return ((uint64_t)load_be32(p) << 32) | (uint64_t)load_be32(p + 4);
}

static void store_be32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)((v >> 24) & 0xffu);
    p[1] = (uint8_t)((v >> 16) & 0xffu);
    p[2] = (uint8_t)((v >> 8) & 0xffu);
    p[3] = (uint8_t)(v & 0xffu);
}

static void store_be64(uint8_t *p, uint64_t v) {
    store_be32(p, (uint32_t)(v >> 32));
    store_be32(p + 4, (uint32_t)(v & 0xffffffffu));
}

typedef struct {
    const uint8_t *data;
    size_t len;
    size_t off;
} rbuf_t;

static bool rbuf_u32(rbuf_t *r, uint32_t *out) {
    if (r->len - r->off < 4) return false;
    *out = load_be32(r->data + r->off);
    r->off += 4;
    return true;
}

static bool rbuf_u64(rbuf_t *r, uint64_t *out) {
    if (r->len - r->off < 8) return false;
    *out = load_be64(r->data + r->off);
    r->off += 8;
    return true;
}

static bool rbuf_bytes(rbuf_t *r, const uint8_t **out_ptr, uint32_t *out_len) {
    uint32_t n = 0;
    if (!rbuf_u32(r, &n)) return false;
    if (r->len - r->off < n) return false;
    *out_ptr = r->data + r->off;
    *out_len = n;
    r->off += n;
    return true;
}

static bool rbuf_cstr(rbuf_t *r, char **out_str, bool forbid_nul) {
    const uint8_t *p = NULL;
    uint32_t n = 0;
    if (!rbuf_bytes(r, &p, &n)) return false;
    if (forbid_nul && memchr(p, '\0', n) != NULL) return false;
    char *s = (char *)malloc((size_t)n + 1);
    if (!s) return false;
    if (n > 0) memcpy(s, p, n);
    s[n] = '\0';
    *out_str = s;
    return true;
}

static bool rbuf_attrs(rbuf_t *r, sftp_attr_t *a) {
    memset(a, 0, sizeof(*a));
    if (!rbuf_u32(r, &a->flags)) return false;
    if (a->flags & SSH_FILEXFER_ATTR_SIZE) {
        if (!rbuf_u64(r, &a->size)) return false;
    }
    if (a->flags & SSH_FILEXFER_ATTR_UIDGID) {
        if (!rbuf_u32(r, &a->uid) || !rbuf_u32(r, &a->gid)) return false;
    }
    if (a->flags & SSH_FILEXFER_ATTR_PERMISSIONS) {
        if (!rbuf_u32(r, &a->perm)) return false;
    }
    if (a->flags & SSH_FILEXFER_ATTR_ACMODTIME) {
        if (!rbuf_u32(r, &a->atime) || !rbuf_u32(r, &a->mtime)) return false;
    }
    if (a->flags & SSH_FILEXFER_ATTR_EXTENDED) {
        uint32_t count = 0;
        if (!rbuf_u32(r, &count)) return false;
        if (count > 256) return false;
        for (uint32_t i = 0; i < count; i++) {
            const uint8_t *k = NULL, *v = NULL;
            uint32_t kl = 0, vl = 0;
            if (!rbuf_bytes(r, &k, &kl) || !rbuf_bytes(r, &v, &vl)) return false;
        }
    }
    return true;
}

typedef struct {
    uint8_t *data;
    size_t len;
    size_t cap;
    bool oom;
} wbuf_t;

static void wbuf_init(wbuf_t *w, uint8_t type) {
    w->cap = 256;
    w->data = (uint8_t *)malloc(w->cap);
    w->oom = (w->data == NULL);
    w->len = 0;
    if (!w->oom) {
        /* Reserve 4 bytes for big-endian frame length + 1 byte type */
        memset(w->data, 0, 4);
        w->data[4] = type;
        w->len = 5;
    }
}

static void wbuf_free(wbuf_t *w) {
    free(w->data);
    w->data = NULL;
    w->len = 0;
    w->cap = 0;
}

static bool wbuf_reserve(wbuf_t *w, size_t extra) {
    if (w->oom) return false;
    if (extra > SIZE_MAX - w->len) {
        w->oom = true;
        return false;
    }
    size_t need = w->len + extra;
    if (need <= w->cap) return true;
    size_t ncap = w->cap ? w->cap : 256;
    while (ncap < need) {
        if (ncap > SIZE_MAX / 2) {
            ncap = need;
            break;
        }
        ncap *= 2;
    }
    uint8_t *nd = (uint8_t *)realloc(w->data, ncap);
    if (!nd) {
        w->oom = true;
        return false;
    }
    w->data = nd;
    w->cap = ncap;
    return true;
}

static void wbuf_u32(wbuf_t *w, uint32_t v) {
    if (!wbuf_reserve(w, 4)) return;
    store_be32(w->data + w->len, v);
    w->len += 4;
}

static void wbuf_u64(wbuf_t *w, uint64_t v) {
    if (!wbuf_reserve(w, 8)) return;
    store_be64(w->data + w->len, v);
    w->len += 8;
}

static void wbuf_bytes(wbuf_t *w, const void *p, uint32_t n) {
    if (!wbuf_reserve(w, 4u + (size_t)n)) return;
    store_be32(w->data + w->len, n);
    w->len += 4;
    if (n > 0) {
        memcpy(w->data + w->len, p, n);
        w->len += n;
    }
}

static void wbuf_cstr(wbuf_t *w, const char *s) {
    size_t n = strlen(s);
    if (n > UINT32_MAX) {
        w->oom = true;
        return;
    }
    wbuf_bytes(w, s, (uint32_t)n);
}

static void wbuf_attrs_from_stat(wbuf_t *w, const struct stat *st) {
    uint32_t flags = SSH_FILEXFER_ATTR_SIZE |
                     SSH_FILEXFER_ATTR_UIDGID |
                     SSH_FILEXFER_ATTR_PERMISSIONS |
                     SSH_FILEXFER_ATTR_ACMODTIME;
    wbuf_u32(w, flags);
    wbuf_u64(w, st->st_size >= 0 ? (uint64_t)st->st_size : 0ULL);
    wbuf_u32(w, (uint32_t)st->st_uid);
    wbuf_u32(w, (uint32_t)st->st_gid);
    wbuf_u32(w, (uint32_t)st->st_mode);
    wbuf_u32(w, (uint32_t)st->st_atime);
    wbuf_u32(w, (uint32_t)st->st_mtime);
}

static bool wbuf_send(wbuf_t *w) {
    if (w->oom || w->len < 5) {
        wbuf_free(w);
        return false;
    }
    store_be32(w->data, (uint32_t)(w->len - 4));
    bool ok = write_all(STDOUT_FILENO, w->data, w->len);
    wbuf_free(w);
    return ok;
}

/* ---------------- Helpers ---------------- */

static uint32_t errno_to_status(int err) {
    switch (err) {
        case 0:
            return SSH_FX_OK;
        case ENOENT:
        case ENOTDIR:
        case ELOOP:
            return SSH_FX_NO_SUCH_FILE;
        case EACCES:
        case EPERM:
        case EROFS:
            return SSH_FX_PERMISSION_DENIED;
        default:
            return SSH_FX_FAILURE;
    }
}

static const char *status_message(uint32_t code) {
    switch (code) {
        case SSH_FX_OK:                return "Success";
        case SSH_FX_EOF:               return "End of file";
        case SSH_FX_NO_SUCH_FILE:      return "No such file";
        case SSH_FX_PERMISSION_DENIED: return "Permission denied";
        case SSH_FX_BAD_MESSAGE:       return "Bad message";
        case SSH_FX_OP_UNSUPPORTED:    return "Operation unsupported";
        default:                       return "Failure";
    }
}

static bool send_status(uint32_t id, uint32_t code, const char *msg) {
    wbuf_t w;
    wbuf_init(&w, SSH_FXP_STATUS);
    wbuf_u32(&w, id);
    wbuf_u32(&w, code);
    wbuf_cstr(&w, msg ? msg : status_message(code));
    wbuf_cstr(&w, "");
    return wbuf_send(&w);
}

static bool send_errno(uint32_t id, int err) {
    return send_status(id, errno_to_status(err), strerror(err));
}

static bool send_attrs(uint32_t id, const struct stat *st) {
    wbuf_t w;
    wbuf_init(&w, SSH_FXP_ATTRS);
    wbuf_u32(&w, id);
    wbuf_attrs_from_stat(&w, st);
    return wbuf_send(&w);
}

static int alloc_handle(bool is_dir, int fd, DIR *dir, const char *path, bool append, uint8_t wire[8]) {
    for (uint32_t i = 0; i < SFTP_MAX_HANDLES; i++) {
        if (!g_handles[i].in_use) {
            char *dup = strdup(path ? path : "");
            if (!dup) return -1;
            uint32_t gen = g_next_gen++;
            if (g_next_gen == 0) g_next_gen = 1;
            g_handles[i].in_use = true;
            g_handles[i].is_dir = is_dir;
            g_handles[i].append = append;
            g_handles[i].fd = fd;
            g_handles[i].dir = dir;
            g_handles[i].path = dup;
            g_handles[i].gen = gen;
            store_be32(wire, i);
            store_be32(wire + 4, gen);
            return (int)i;
        }
    }
    return -1;
}

static handle_t *lookup_handle(const uint8_t *wire, uint32_t len) {
    if (len != 8) return NULL;
    uint32_t idx = load_be32(wire);
    uint32_t gen = load_be32(wire + 4);
    if (idx >= SFTP_MAX_HANDLES) return NULL;
    handle_t *h = &g_handles[idx];
    if (!h->in_use || h->gen != gen) return NULL;
    return h;
}

static void release_handle(handle_t *h) {
    if (!h || !h->in_use) return;
    if (h->is_dir) {
        if (h->dir) closedir(h->dir);
    } else {
        if (h->fd >= 0) close(h->fd);
    }
    free(h->path);
    memset(h, 0, sizeof(*h));
    h->fd = -1;
}

static void format_mode(mode_t m, char out[11]) {
    if (S_ISREG(m))       out[0] = '-';
    else if (S_ISDIR(m))  out[0] = 'd';
    else if (S_ISLNK(m))  out[0] = 'l';
    else if (S_ISCHR(m))  out[0] = 'c';
    else if (S_ISBLK(m))  out[0] = 'b';
    else if (S_ISFIFO(m)) out[0] = 'p';
    else if (S_ISSOCK(m)) out[0] = 's';
    else                  out[0] = '?';

    out[1] = (m & S_IRUSR) ? 'r' : '-';
    out[2] = (m & S_IWUSR) ? 'w' : '-';
    out[3] = (m & S_ISUID) ? ((m & S_IXUSR) ? 's' : 'S') : ((m & S_IXUSR) ? 'x' : '-');
    out[4] = (m & S_IRGRP) ? 'r' : '-';
    out[5] = (m & S_IWGRP) ? 'w' : '-';
    out[6] = (m & S_ISGID) ? ((m & S_IXGRP) ? 's' : 'S') : ((m & S_IXGRP) ? 'x' : '-');
    out[7] = (m & S_IROTH) ? 'r' : '-';
    out[8] = (m & S_IWOTH) ? 'w' : '-';
    out[9] = (m & S_ISVTX) ? ((m & S_IXOTH) ? 't' : 'T') : ((m & S_IXOTH) ? 'x' : '-');
    out[10] = '\0';
}

static void format_longname(const char *name, const struct stat *st, char *out, size_t cap) {
    static const char *months[12] = {
        "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"
    };
    char mbuf[11];
    format_mode(st->st_mode, mbuf);

    char ubuf[16], gbuf[16];
    if (st->st_uid == 0) snprintf(ubuf, sizeof(ubuf), "root");
    else snprintf(ubuf, sizeof(ubuf), "%u", (unsigned)st->st_uid);
    if (st->st_gid == 0) snprintf(gbuf, sizeof(gbuf), "root");
    else snprintf(gbuf, sizeof(gbuf), "%u", (unsigned)st->st_gid);

    struct tm tmv;
    time_t mt = st->st_mtime;
    time_t now = time(NULL);
    if (!gmtime_r(&mt, &tmv)) {
        memset(&tmv, 0, sizeof(tmv));
    }
    int mon = (tmv.tm_mon >= 0 && tmv.tm_mon < 12) ? tmv.tm_mon : 0;
    char tbuf[32];
    if (now > mt + 15552000 || mt > now + 3600) {
        snprintf(tbuf, sizeof(tbuf), "%s %2d  %4d", months[mon], tmv.tm_mday, tmv.tm_year + 1900);
    } else {
        snprintf(tbuf, sizeof(tbuf), "%s %2d %02d:%02d", months[mon], tmv.tm_mday, tmv.tm_hour, tmv.tm_min);
    }

    snprintf(out, cap, "%s %3lu %-8s %-8s %8llu %s %s",
             mbuf,
             (unsigned long)st->st_nlink,
             ubuf,
             gbuf,
             (unsigned long long)(st->st_size >= 0 ? st->st_size : 0),
             tbuf,
             name);
}

static int apply_attrs_path(const char *path, const sftp_attr_t *a) {
    if (a->flags & SSH_FILEXFER_ATTR_SIZE) {
        if (truncate(path, (off_t)a->size) != 0) return errno;
    }
    if (a->flags & SSH_FILEXFER_ATTR_UIDGID) {
        if (chown(path, (uid_t)a->uid, (gid_t)a->gid) != 0) return errno;
    }
    if (a->flags & SSH_FILEXFER_ATTR_PERMISSIONS) {
        if (chmod(path, (mode_t)(a->perm & 07777u)) != 0) return errno;
    }
    if (a->flags & SSH_FILEXFER_ATTR_ACMODTIME) {
        struct timespec ts[2];
        ts[0].tv_sec = (time_t)a->atime;
        ts[0].tv_nsec = 0;
        ts[1].tv_sec = (time_t)a->mtime;
        ts[1].tv_nsec = 0;
        if (utimensat(AT_FDCWD, path, ts, 0) != 0) return errno;
    }
    return 0;
}

static int apply_attrs_fd(int fd, const sftp_attr_t *a) {
    if (a->flags & SSH_FILEXFER_ATTR_SIZE) {
        if (ftruncate(fd, (off_t)a->size) != 0) return errno;
    }
    if (a->flags & SSH_FILEXFER_ATTR_UIDGID) {
        if (fchown(fd, (uid_t)a->uid, (gid_t)a->gid) != 0) return errno;
    }
    if (a->flags & SSH_FILEXFER_ATTR_PERMISSIONS) {
        if (fchmod(fd, (mode_t)(a->perm & 07777u)) != 0) return errno;
    }
    if (a->flags & SSH_FILEXFER_ATTR_ACMODTIME) {
        struct timespec ts[2];
        ts[0].tv_sec = (time_t)a->atime;
        ts[0].tv_nsec = 0;
        ts[1].tv_sec = (time_t)a->mtime;
        ts[1].tv_nsec = 0;
        if (futimens(fd, ts) != 0) return errno;
    }
    return 0;
}

static bool send_statvfs_reply(uint32_t id, const struct statvfs *st) {
    uint64_t f_flag = 0;
    if (st->f_flag & ST_RDONLY) f_flag |= SSH_FXE_STATVFS_ST_RDONLY;
    if (st->f_flag & ST_NOSUID) f_flag |= SSH_FXE_STATVFS_ST_NOSUID;

    wbuf_t w;
    wbuf_init(&w, SSH_FXP_EXTENDED_REPLY);
    wbuf_u32(&w, id);
    wbuf_u64(&w, (uint64_t)st->f_bsize);
    wbuf_u64(&w, (uint64_t)st->f_frsize);
    wbuf_u64(&w, (uint64_t)st->f_blocks);
    wbuf_u64(&w, (uint64_t)st->f_bfree);
    wbuf_u64(&w, (uint64_t)st->f_bavail);
    wbuf_u64(&w, (uint64_t)st->f_files);
    wbuf_u64(&w, (uint64_t)st->f_ffree);
    wbuf_u64(&w, (uint64_t)st->f_favail);
    wbuf_u64(&w, (uint64_t)st->f_fsid);
    wbuf_u64(&w, f_flag);
    wbuf_u64(&w, (uint64_t)st->f_namemax);
    return wbuf_send(&w);
}

/* ---------------- Packet handlers ---------------- */

static bool handle_init(rbuf_t *r) {
    uint32_t client_ver = 0;
    if (!rbuf_u32(r, &client_ver)) return false;
    (void)client_ver;

    wbuf_t w;
    wbuf_init(&w, SSH_FXP_VERSION);
    wbuf_u32(&w, SFTP_VERSION);
    wbuf_cstr(&w, "posix-rename@openssh.com");
    wbuf_cstr(&w, "1");
    wbuf_cstr(&w, "statvfs@openssh.com");
    wbuf_cstr(&w, "2");
    wbuf_cstr(&w, "fstatvfs@openssh.com");
    wbuf_cstr(&w, "2");
    wbuf_cstr(&w, "hardlink@openssh.com");
    wbuf_cstr(&w, "1");
    wbuf_cstr(&w, "fsync@openssh.com");
    wbuf_cstr(&w, "1");
    wbuf_cstr(&w, "limits@openssh.com");
    wbuf_cstr(&w, "1");
    return wbuf_send(&w);
}

static bool handle_open(uint32_t id, rbuf_t *r) {
    char *path = NULL;
    uint32_t pflags = 0;
    sftp_attr_t attrs;
    if (!rbuf_cstr(r, &path, true) || !rbuf_u32(r, &pflags) || !rbuf_attrs(r, &attrs)) {
        free(path);
        return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    }

    int oflags = 0;
    if ((pflags & SSH_FXF_READ) && (pflags & SSH_FXF_WRITE)) oflags = O_RDWR;
    else if (pflags & SSH_FXF_WRITE) oflags = O_WRONLY;
    else oflags = O_RDONLY;

    if (pflags & SSH_FXF_APPEND) oflags |= O_APPEND;
    if (pflags & SSH_FXF_CREAT)  oflags |= O_CREAT;
    if (pflags & SSH_FXF_TRUNC)  oflags |= O_TRUNC;
    if (pflags & SSH_FXF_EXCL)   oflags |= O_EXCL;

    mode_t mode = (attrs.flags & SSH_FILEXFER_ATTR_PERMISSIONS)
                      ? (mode_t)(attrs.perm & 07777u)
                      : 0666;
    int fd = open(path, oflags, mode);
    if (fd < 0) {
        int err = errno;
        free(path);
        return send_errno(id, err);
    }

    uint8_t wire[8];
    if (alloc_handle(false, fd, NULL, path, (pflags & SSH_FXF_APPEND) != 0, wire) < 0) {
        close(fd);
        free(path);
        return send_status(id, SSH_FX_FAILURE, "Too many open handles");
    }
    free(path);

    wbuf_t w;
    wbuf_init(&w, SSH_FXP_HANDLE);
    wbuf_u32(&w, id);
    wbuf_bytes(&w, wire, 8);
    return wbuf_send(&w);
}

static bool handle_close(uint32_t id, rbuf_t *r) {
    const uint8_t *hw = NULL;
    uint32_t hl = 0;
    if (!rbuf_bytes(r, &hw, &hl)) return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    handle_t *h = lookup_handle(hw, hl);
    if (!h) return send_status(id, SSH_FX_FAILURE, "Invalid handle");
    release_handle(h);
    return send_status(id, SSH_FX_OK, NULL);
}

static bool handle_read(uint32_t id, rbuf_t *r) {
    const uint8_t *hw = NULL;
    uint32_t hl = 0;
    uint64_t off = 0;
    uint32_t len = 0;
    if (!rbuf_bytes(r, &hw, &hl) || !rbuf_u64(r, &off) || !rbuf_u32(r, &len)) {
        return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    }
    handle_t *h = lookup_handle(hw, hl);
    if (!h || h->is_dir || h->fd < 0) {
        return send_status(id, SSH_FX_FAILURE, "Invalid file handle");
    }
    if (len > SFTP_MAX_READ_LEN) len = SFTP_MAX_READ_LEN;

    uint8_t *buf = len > 0 ? (uint8_t *)malloc(len) : NULL;
    if (len > 0 && !buf) return send_status(id, SSH_FX_FAILURE, "Out of memory");

    ssize_t n;
    do {
        n = pread(h->fd, buf, len, (off_t)off);
    } while (n < 0 && errno == EINTR);

    if (n < 0) {
        int err = errno;
        free(buf);
        return send_errno(id, err);
    }
    if (n == 0) {
        free(buf);
        return send_status(id, SSH_FX_EOF, NULL);
    }

    wbuf_t w;
    wbuf_init(&w, SSH_FXP_DATA);
    wbuf_u32(&w, id);
    wbuf_bytes(&w, buf, (uint32_t)n);
    free(buf);
    return wbuf_send(&w);
}

static bool handle_write(uint32_t id, rbuf_t *r) {
    const uint8_t *hw = NULL, *data = NULL;
    uint32_t hl = 0, dlen = 0;
    uint64_t off = 0;
    if (!rbuf_bytes(r, &hw, &hl) || !rbuf_u64(r, &off) || !rbuf_bytes(r, &data, &dlen)) {
        return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    }
    handle_t *h = lookup_handle(hw, hl);
    if (!h || h->is_dir || h->fd < 0) {
        return send_status(id, SSH_FX_FAILURE, "Invalid file handle");
    }

    size_t done = 0;
    while (done < dlen) {
        ssize_t n;
        if (h->append) {
            n = write(h->fd, data + done, dlen - done);
        } else {
            n = pwrite(h->fd, data + done, dlen - done, (off_t)(off + done));
        }
        if (n < 0) {
            if (errno == EINTR) continue;
            return send_errno(id, errno);
        }
        if (n == 0) return send_status(id, SSH_FX_FAILURE, "Short write");
        done += (size_t)n;
    }
    return send_status(id, SSH_FX_OK, NULL);
}

static bool handle_stat_common(uint32_t id, rbuf_t *r, bool follow_links) {
    char *path = NULL;
    if (!rbuf_cstr(r, &path, true)) return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    struct stat st;
    int rc = follow_links ? stat(path, &st) : lstat(path, &st);
    int err = errno;
    free(path);
    if (rc != 0) return send_errno(id, err);
    return send_attrs(id, &st);
}

static bool handle_fstat(uint32_t id, rbuf_t *r) {
    const uint8_t *hw = NULL;
    uint32_t hl = 0;
    if (!rbuf_bytes(r, &hw, &hl)) return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    handle_t *h = lookup_handle(hw, hl);
    if (!h) return send_status(id, SSH_FX_FAILURE, "Invalid handle");
    struct stat st;
    int fd = h->is_dir ? (h->dir ? dirfd(h->dir) : -1) : h->fd;
    if (fd < 0 || fstat(fd, &st) != 0) return send_errno(id, errno);
    return send_attrs(id, &st);
}

static bool handle_setstat(uint32_t id, rbuf_t *r) {
    char *path = NULL;
    sftp_attr_t a;
    if (!rbuf_cstr(r, &path, true) || !rbuf_attrs(r, &a)) {
        free(path);
        return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    }
    int err = apply_attrs_path(path, &a);
    free(path);
    return err == 0 ? send_status(id, SSH_FX_OK, NULL) : send_errno(id, err);
}

static bool handle_fsetstat(uint32_t id, rbuf_t *r) {
    const uint8_t *hw = NULL;
    uint32_t hl = 0;
    sftp_attr_t a;
    if (!rbuf_bytes(r, &hw, &hl) || !rbuf_attrs(r, &a)) {
        return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    }
    handle_t *h = lookup_handle(hw, hl);
    if (!h || h->is_dir || h->fd < 0) {
        return send_status(id, SSH_FX_FAILURE, "Invalid file handle");
    }
    int err = apply_attrs_fd(h->fd, &a);
    return err == 0 ? send_status(id, SSH_FX_OK, NULL) : send_errno(id, err);
}

static bool handle_opendir(uint32_t id, rbuf_t *r) {
    char *path = NULL;
    if (!rbuf_cstr(r, &path, true)) return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    DIR *d = opendir(path[0] ? path : ".");
    if (!d) {
        int err = errno;
        free(path);
        return send_errno(id, err);
    }
    uint8_t wire[8];
    if (alloc_handle(true, -1, d, path[0] ? path : ".", false, wire) < 0) {
        closedir(d);
        free(path);
        return send_status(id, SSH_FX_FAILURE, "Too many open handles");
    }
    free(path);

    wbuf_t w;
    wbuf_init(&w, SSH_FXP_HANDLE);
    wbuf_u32(&w, id);
    wbuf_bytes(&w, wire, 8);
    return wbuf_send(&w);
}

static bool handle_readdir(uint32_t id, rbuf_t *r) {
    const uint8_t *hw = NULL;
    uint32_t hl = 0;
    if (!rbuf_bytes(r, &hw, &hl)) return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    handle_t *h = lookup_handle(hw, hl);
    if (!h || !h->is_dir || !h->dir) {
        return send_status(id, SSH_FX_FAILURE, "Invalid directory handle");
    }

    wbuf_t w;
    wbuf_init(&w, SSH_FXP_NAME);
    wbuf_u32(&w, id);
    size_t count_off = w.len;
    wbuf_u32(&w, 0); /* patched below */

    uint32_t count = 0;
    while (count < SFTP_READDIR_BATCH) {
        errno = 0;
        struct dirent *de = readdir(h->dir);
        if (!de) {
            if (errno != 0 && count == 0) {
                int err = errno;
                wbuf_free(&w);
                return send_errno(id, err);
            }
            break;
        }
        char full[PATH_MAX];
        if (strcmp(h->path, "/") == 0) {
            snprintf(full, sizeof(full), "/%s", de->d_name);
        } else {
            snprintf(full, sizeof(full), "%s/%s", h->path, de->d_name);
        }
        struct stat st;
        if (lstat(full, &st) != 0) {
            memset(&st, 0, sizeof(st));
        }
        char longname[PATH_MAX + 128];
        format_longname(de->d_name, &st, longname, sizeof(longname));
        wbuf_cstr(&w, de->d_name);
        wbuf_cstr(&w, longname);
        wbuf_attrs_from_stat(&w, &st);
        count++;
    }

    if (count == 0) {
        wbuf_free(&w);
        return send_status(id, SSH_FX_EOF, NULL);
    }
    if (!w.oom) {
        store_be32(w.data + count_off, count);
    }
    return wbuf_send(&w);
}

static bool handle_remove(uint32_t id, rbuf_t *r) {
    char *path = NULL;
    if (!rbuf_cstr(r, &path, true)) return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    int rc = unlink(path);
    int err = errno;
    free(path);
    return rc == 0 ? send_status(id, SSH_FX_OK, NULL) : send_errno(id, err);
}

static bool handle_mkdir(uint32_t id, rbuf_t *r) {
    char *path = NULL;
    sftp_attr_t a;
    if (!rbuf_cstr(r, &path, true) || !rbuf_attrs(r, &a)) {
        free(path);
        return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    }
    mode_t mode = (a.flags & SSH_FILEXFER_ATTR_PERMISSIONS)
                      ? (mode_t)(a.perm & 07777u)
                      : 0777;
    int rc = mkdir(path, mode);
    int err = errno;
    free(path);
    return rc == 0 ? send_status(id, SSH_FX_OK, NULL) : send_errno(id, err);
}

static bool handle_rmdir(uint32_t id, rbuf_t *r) {
    char *path = NULL;
    if (!rbuf_cstr(r, &path, true)) return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    int rc = rmdir(path);
    int err = errno;
    free(path);
    return rc == 0 ? send_status(id, SSH_FX_OK, NULL) : send_errno(id, err);
}

static bool handle_realpath(uint32_t id, rbuf_t *r) {
    char *path = NULL;
    if (!rbuf_cstr(r, &path, true)) return send_status(id, SSH_FX_BAD_MESSAGE, NULL);

    char input[PATH_MAX];
    if (path[0] == '\0' || strcmp(path, ".") == 0) {
        if (!getcwd(input, sizeof(input))) {
            snprintf(input, sizeof(input), "/");
        }
    } else if (strcmp(path, "~") == 0 || strncmp(path, "~/", 2) == 0) {
        const char *home = getenv("HOME");
        if (!home || !home[0]) home = "/root";
        if (path[1] == '\0') snprintf(input, sizeof(input), "%s", home);
        else snprintf(input, sizeof(input), "%s/%s", home, path + 2);
    } else {
        snprintf(input, sizeof(input), "%s", path);
    }
    free(path);

    char resolved[PATH_MAX];
    if (!realpath(input, resolved)) {
        return send_errno(id, errno);
    }

    wbuf_t w;
    wbuf_init(&w, SSH_FXP_NAME);
    wbuf_u32(&w, id);
    wbuf_u32(&w, 1);
    wbuf_cstr(&w, resolved);
    wbuf_cstr(&w, resolved);
    wbuf_u32(&w, 0); /* empty attrs */
    return wbuf_send(&w);
}

static bool handle_rename(uint32_t id, rbuf_t *r, bool posix_overwrite) {
    char *oldp = NULL, *newp = NULL;
    if (!rbuf_cstr(r, &oldp, true) || !rbuf_cstr(r, &newp, true)) {
        free(oldp);
        free(newp);
        return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    }
    if (!posix_overwrite) {
        struct stat st;
        if (lstat(newp, &st) == 0) {
            free(oldp);
            free(newp);
            return send_status(id, SSH_FX_FAILURE, "Target already exists");
        }
    }
    int rc = rename(oldp, newp);
    int err = errno;
    free(oldp);
    free(newp);
    return rc == 0 ? send_status(id, SSH_FX_OK, NULL) : send_errno(id, err);
}

static bool handle_readlink(uint32_t id, rbuf_t *r) {
    char *path = NULL;
    if (!rbuf_cstr(r, &path, true)) return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    char target[PATH_MAX];
    ssize_t n = readlink(path, target, sizeof(target) - 1);
    int err = errno;
    free(path);
    if (n < 0) return send_errno(id, err);
    target[n] = '\0';

    wbuf_t w;
    wbuf_init(&w, SSH_FXP_NAME);
    wbuf_u32(&w, id);
    wbuf_u32(&w, 1);
    wbuf_cstr(&w, target);
    wbuf_cstr(&w, target);
    wbuf_u32(&w, 0);
    return wbuf_send(&w);
}

static bool handle_symlink(uint32_t id, rbuf_t *r) {
    /* OpenSSH SFTP v3 wire order: targetpath first, linkpath second */
    char *target = NULL, *linkp = NULL;
    if (!rbuf_cstr(r, &target, true) || !rbuf_cstr(r, &linkp, true)) {
        free(target);
        free(linkp);
        return send_status(id, SSH_FX_BAD_MESSAGE, NULL);
    }
    int rc = symlink(target, linkp);
    int err = errno;
    free(target);
    free(linkp);
    return rc == 0 ? send_status(id, SSH_FX_OK, NULL) : send_errno(id, err);
}

static bool handle_extended(uint32_t id, rbuf_t *r) {
    char *req = NULL;
    if (!rbuf_cstr(r, &req, true)) return send_status(id, SSH_FX_BAD_MESSAGE, NULL);

    bool ok;
    if (strcmp(req, "posix-rename@openssh.com") == 0) {
        ok = handle_rename(id, r, true);
    } else if (strcmp(req, "hardlink@openssh.com") == 0) {
        char *oldp = NULL, *newp = NULL;
        if (!rbuf_cstr(r, &oldp, true) || !rbuf_cstr(r, &newp, true)) {
            free(oldp);
            free(newp);
            ok = send_status(id, SSH_FX_BAD_MESSAGE, NULL);
        } else {
            int rc = link(oldp, newp);
            int err = errno;
            free(oldp);
            free(newp);
            ok = (rc == 0) ? send_status(id, SSH_FX_OK, NULL) : send_errno(id, err);
        }
    } else if (strcmp(req, "fsync@openssh.com") == 0) {
        const uint8_t *hw = NULL;
        uint32_t hl = 0;
        if (!rbuf_bytes(r, &hw, &hl)) {
            ok = send_status(id, SSH_FX_BAD_MESSAGE, NULL);
        } else {
            handle_t *h = lookup_handle(hw, hl);
            if (!h || h->is_dir || h->fd < 0) {
                ok = send_status(id, SSH_FX_FAILURE, "Invalid file handle");
            } else {
                ok = (fsync(h->fd) == 0) ? send_status(id, SSH_FX_OK, NULL) : send_errno(id, errno);
            }
        }
    } else if (strcmp(req, "statvfs@openssh.com") == 0) {
        char *path = NULL;
        if (!rbuf_cstr(r, &path, true)) {
            ok = send_status(id, SSH_FX_BAD_MESSAGE, NULL);
        } else {
            struct statvfs st;
            int rc = statvfs(path[0] ? path : "/", &st);
            int err = errno;
            free(path);
            ok = (rc == 0) ? send_statvfs_reply(id, &st) : send_errno(id, err);
        }
    } else if (strcmp(req, "fstatvfs@openssh.com") == 0) {
        const uint8_t *hw = NULL;
        uint32_t hl = 0;
        if (!rbuf_bytes(r, &hw, &hl)) {
            ok = send_status(id, SSH_FX_BAD_MESSAGE, NULL);
        } else {
            handle_t *h = lookup_handle(hw, hl);
            int fd = h ? (h->is_dir ? (h->dir ? dirfd(h->dir) : -1) : h->fd) : -1;
            struct statvfs st;
            if (fd < 0) {
                ok = send_status(id, SSH_FX_FAILURE, "Invalid handle");
            } else if (fstatvfs(fd, &st) != 0) {
                ok = send_errno(id, errno);
            } else {
                ok = send_statvfs_reply(id, &st);
            }
        }
    } else if (strcmp(req, "limits@openssh.com") == 0) {
        wbuf_t w;
        wbuf_init(&w, SSH_FXP_EXTENDED_REPLY);
        wbuf_u32(&w, id);
        wbuf_u64(&w, SFTP_MAX_PACKET_LEN);
        wbuf_u64(&w, SFTP_MAX_READ_LEN);
        wbuf_u64(&w, SFTP_MAX_WRITE_LEN);
        wbuf_u64(&w, SFTP_MAX_HANDLES - 16u);
        ok = wbuf_send(&w);
    } else {
        ok = send_status(id, SSH_FX_OP_UNSUPPORTED, "Unsupported extension");
    }

    free(req);
    return ok;
}

int main(int argc, char **argv) {
    if (argc > 1 && (strcmp(argv[1], "-V") == 0 || strcmp(argv[1], "--version") == 0)) {
        printf("spx-sftp-server (SFTP v3)\n");
        return 0;
    }

    signal(SIGPIPE, SIG_IGN);
    for (uint32_t i = 0; i < SFTP_MAX_HANDLES; i++) {
        g_handles[i].fd = -1;
    }

    uint8_t *pkt = NULL;
    size_t pkt_cap = 0;

    for (;;) {
        uint8_t hdr[4];
        int rr = read_exact(STDIN_FILENO, hdr, 4);
        if (rr <= 0) break;

        uint32_t plen = load_be32(hdr);
        if (plen == 0 || plen > SFTP_MAX_PACKET_LEN) break;

        if (plen > pkt_cap) {
            uint8_t *np = (uint8_t *)realloc(pkt, plen);
            if (!np) break;
            pkt = np;
            pkt_cap = plen;
        }
        if (read_exact(STDIN_FILENO, pkt, plen) <= 0) break;

        uint8_t type = pkt[0];
        rbuf_t r = { .data = pkt + 1, .len = plen - 1, .off = 0 };

        if (type == SSH_FXP_INIT) {
            if (!handle_init(&r)) break;
            continue;
        }

        uint32_t id = 0;
        if (!rbuf_u32(&r, &id)) break;

        bool ok = true;
        switch (type) {
            case SSH_FXP_OPEN:     ok = handle_open(id, &r); break;
            case SSH_FXP_CLOSE:    ok = handle_close(id, &r); break;
            case SSH_FXP_READ:     ok = handle_read(id, &r); break;
            case SSH_FXP_WRITE:    ok = handle_write(id, &r); break;
            case SSH_FXP_LSTAT:    ok = handle_stat_common(id, &r, false); break;
            case SSH_FXP_STAT:     ok = handle_stat_common(id, &r, true); break;
            case SSH_FXP_FSTAT:    ok = handle_fstat(id, &r); break;
            case SSH_FXP_SETSTAT:  ok = handle_setstat(id, &r); break;
            case SSH_FXP_FSETSTAT: ok = handle_fsetstat(id, &r); break;
            case SSH_FXP_OPENDIR:  ok = handle_opendir(id, &r); break;
            case SSH_FXP_READDIR:  ok = handle_readdir(id, &r); break;
            case SSH_FXP_REMOVE:   ok = handle_remove(id, &r); break;
            case SSH_FXP_MKDIR:    ok = handle_mkdir(id, &r); break;
            case SSH_FXP_RMDIR:    ok = handle_rmdir(id, &r); break;
            case SSH_FXP_REALPATH: ok = handle_realpath(id, &r); break;
            case SSH_FXP_RENAME:   ok = handle_rename(id, &r, false); break;
            case SSH_FXP_READLINK: ok = handle_readlink(id, &r); break;
            case SSH_FXP_SYMLINK:  ok = handle_symlink(id, &r); break;
            case SSH_FXP_EXTENDED: ok = handle_extended(id, &r); break;
            default:
                ok = send_status(id, SSH_FX_OP_UNSUPPORTED, "Unsupported request");
                break;
        }
        if (!ok) break;
    }

    for (uint32_t i = 0; i < SFTP_MAX_HANDLES; i++) {
        release_handle(&g_handles[i]);
    }
    free(pkt);
    return 0;
}
