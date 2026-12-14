/*
 * spx-susfs-ctl: minimal static ARM64 command-line client for KernelSU-Next
 * susfs_guard_lkm supercall configuration on Surface Pro X builds.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

#define KSU_INSTALL_MAGIC1 0xDEADBEEF
#define SUSFS_MAGIC        0xFAFAFAFA
#define ERR_CMD_NOT_SUPPORTED 126

#define CMD_SUSFS_ADD_SUS_PATH                   0x55550
#define CMD_SUSFS_ADD_SUS_PATH_LOOP              0x55553
#define CMD_SUSFS_HIDE_SUS_MNTS_FOR_NON_SU_PROCS 0x55561
#define CMD_SUSFS_ENABLE_LOG                     0x555a0
#define CMD_SUSFS_SET_CMDLINE_OR_BOOTCONFIG      0x555b0
#define CMD_SUSFS_ADD_OPEN_REDIRECT              0x555c0
#define CMD_SUSFS_SHOW_VERSION                   0x555e1
#define CMD_SUSFS_SHOW_ENABLED_FEATURES          0x555e2
#define CMD_SUSFS_ENABLE_AVC_LOG_SPOOFING        0x60010
#define CMD_SUSFS_ADD_SUS_MAP                    0x60020

#define SUSFS_MAX_LEN_PATHNAME 256
#define SUSFS_ENABLED_FEATURES_SIZE 8192
#define SUSFS_MAX_VERSION_BUFSIZE 16

struct st_susfs_sus_path {
    char target_pathname[SUSFS_MAX_LEN_PATHNAME];
    int err;
};

struct st_susfs_sus_map {
    char target_pathname[SUSFS_MAX_LEN_PATHNAME];
    int err;
};

struct st_susfs_log {
    bool enabled;
    int err;
};

struct st_susfs_avc {
    bool enabled;
    int err;
};

struct st_susfs_hide_mnt {
    bool enabled;
    int err;
};

struct st_susfs_open_redirect {
    char target_pathname[SUSFS_MAX_LEN_PATHNAME];
    char redirected_pathname[SUSFS_MAX_LEN_PATHNAME];
    int uid_scheme;
    int err;
};

struct st_susfs_version {
    char susfs_version[SUSFS_MAX_VERSION_BUFSIZE];
    int err;
};

struct st_susfs_features {
    char enabled_features[SUSFS_ENABLED_FEATURES_SIZE];
    int err;
};

static int susfs_call(unsigned int cmd, void *payload)
{
    return (int)syscall(SYS_reboot, KSU_INSTALL_MAGIC1, SUSFS_MAGIC, cmd, payload);
}

static void copy_path(char *dst, size_t dst_size, const char *src)
{
    size_t n = strlen(src);
    if (n >= dst_size) {
        n = dst_size - 1;
    }
    memcpy(dst, src, n);
    dst[n] = '\0';
}

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr,
                "Usage: %s version|features|add_sus_map <path>|add_sus_path <path>|"
                "add_sus_path_loop <path>|hide_sus_mnts <0|1>|avc_spoof <0|1>|"
                "enable_log <0|1>|add_open_redirect <target> <redirect> <uid_scheme>\n",
                argv[0]);
        return 2;
    }

    const char *cmd = argv[1];
    if (!strcmp(cmd, "version")) {
        struct st_susfs_version s;
        memset(&s, 0, sizeof(s));
        s.err = ERR_CMD_NOT_SUPPORTED;
        susfs_call(CMD_SUSFS_SHOW_VERSION, &s);
        if (s.err) {
            fprintf(stderr, "err=%d\n", s.err);
            return 1;
        }
        printf("%s\n", s.susfs_version);
        return 0;
    }

    if (!strcmp(cmd, "features")) {
        struct st_susfs_features *s = calloc(1, sizeof(*s));
        if (!s) {
            return 1;
        }
        s->err = ERR_CMD_NOT_SUPPORTED;
        susfs_call(CMD_SUSFS_SHOW_ENABLED_FEATURES, s);
        int err = s->err;
        if (!err) {
            printf("%s", s->enabled_features);
        } else {
            fprintf(stderr, "err=%d\n", err);
        }
        free(s);
        return err ? 1 : 0;
    }

    if (!strcmp(cmd, "add_sus_map") && argc >= 3) {
        struct st_susfs_sus_map s;
        memset(&s, 0, sizeof(s));
        copy_path(s.target_pathname, sizeof(s.target_pathname), argv[2]);
        s.err = ERR_CMD_NOT_SUPPORTED;
        susfs_call(CMD_SUSFS_ADD_SUS_MAP, &s);
        if (s.err) {
            fprintf(stderr, "add_sus_map(%s) err=%d\n", argv[2], s.err);
            return 1;
        }
        return 0;
    }

    if ((!strcmp(cmd, "add_sus_path") || !strcmp(cmd, "add_sus_path_loop")) && argc >= 3) {
        struct st_susfs_sus_path s;
        memset(&s, 0, sizeof(s));
        copy_path(s.target_pathname, sizeof(s.target_pathname), argv[2]);
        s.err = ERR_CMD_NOT_SUPPORTED;
        susfs_call(!strcmp(cmd, "add_sus_path") ? CMD_SUSFS_ADD_SUS_PATH : CMD_SUSFS_ADD_SUS_PATH_LOOP, &s);
        if (s.err) {
            fprintf(stderr, "%s(%s) err=%d\n", cmd, argv[2], s.err);
            return 1;
        }
        return 0;
    }

    if (!strcmp(cmd, "hide_sus_mnts") && argc >= 3) {
        struct st_susfs_hide_mnt s;
        memset(&s, 0, sizeof(s));
        s.enabled = atoi(argv[2]) != 0;
        s.err = ERR_CMD_NOT_SUPPORTED;
        susfs_call(CMD_SUSFS_HIDE_SUS_MNTS_FOR_NON_SU_PROCS, &s);
        if (s.err) {
            fprintf(stderr, "hide_sus_mnts err=%d\n", s.err);
            return 1;
        }
        return 0;
    }

    if (!strcmp(cmd, "avc_spoof") && argc >= 3) {
        struct st_susfs_avc s;
        memset(&s, 0, sizeof(s));
        s.enabled = atoi(argv[2]) != 0;
        s.err = ERR_CMD_NOT_SUPPORTED;
        susfs_call(CMD_SUSFS_ENABLE_AVC_LOG_SPOOFING, &s);
        if (s.err) {
            fprintf(stderr, "avc_spoof err=%d\n", s.err);
            return 1;
        }
        return 0;
    }

    if (!strcmp(cmd, "enable_log") && argc >= 3) {
        struct st_susfs_log s;
        memset(&s, 0, sizeof(s));
        s.enabled = atoi(argv[2]) != 0;
        s.err = ERR_CMD_NOT_SUPPORTED;
        susfs_call(CMD_SUSFS_ENABLE_LOG, &s);
        if (s.err) {
            fprintf(stderr, "enable_log err=%d\n", s.err);
            return 1;
        }
        return 0;
    }

    if (!strcmp(cmd, "add_open_redirect") && argc >= 5) {
        struct st_susfs_open_redirect s;
        memset(&s, 0, sizeof(s));
        copy_path(s.target_pathname, sizeof(s.target_pathname), argv[2]);
        copy_path(s.redirected_pathname, sizeof(s.redirected_pathname), argv[3]);
        s.uid_scheme = atoi(argv[4]);
        s.err = ERR_CMD_NOT_SUPPORTED;
        susfs_call(CMD_SUSFS_ADD_OPEN_REDIRECT, &s);
        if (s.err) {
            fprintf(stderr, "add_open_redirect err=%d\n", s.err);
            return 1;
        }
        return 0;
    }

    fprintf(stderr, "Unknown or invalid arguments: %s\n", cmd);
    return 2;
}
