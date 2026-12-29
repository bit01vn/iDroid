// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "async_writer.h"
#include "store.h"
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <unistd.h>

#define TB_ASYNC_MAGIC UINT32_C(0x54424131)
typedef struct { uint32_t magic, route, key_len, payload_len; } Header;

int tb_async_submit(int fd, uint32_t route, const void *key, size_t key_len,
                    const void *payload, size_t payload_len) {
    if (!key || !payload || !key_len || !payload_len || route >= TB_ASYNC_MAX_ROUTES ||
        key_len > TB_ASYNC_MAX_CONTENT || payload_len > TB_ASYNC_MAX_CONTENT - key_len) {
        errno = EINVAL; return -1;
    }
    Header header = {TB_ASYNC_MAGIC, route, (uint32_t)key_len, (uint32_t)payload_len};
    struct iovec iov[] = {{&header, sizeof header}, {(void *)key, key_len},
                          {(void *)payload, payload_len}};
    struct msghdr msg = {.msg_iov = iov, .msg_iovlen = 3};
    ssize_t n = sendmsg(fd, &msg, MSG_DONTWAIT | MSG_NOSIGNAL);
    if (n < 0) return -1;
    if ((size_t)n != sizeof header + key_len + payload_len) { errno = EIO; return -1; }
    return 0;
}

int tb_async_serve(int fd, const TbAsyncRoute *routes, size_t count, TbAsyncStats *stats) {
    if (!routes || !stats || !count || count > TB_ASYNC_MAX_ROUTES) { errno = EINVAL; return -1; }
    int type, domain; socklen_t nopt = sizeof type;
    if (getsockopt(fd, SOL_SOCKET, SO_TYPE, &type, &nopt) || type != SOCK_SEQPACKET) {
        errno = EINVAL; return -1;
    }
    nopt = sizeof domain;
    if (getsockopt(fd, SOL_SOCKET, SO_DOMAIN, &domain, &nopt) || domain != AF_UNIX) {
        errno = EINVAL; return -1;
    }
    struct ucred peer; nopt = sizeof peer;
    if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &nopt) || peer.uid != geteuid()) {
        errno = EACCES; return -1;
    }
    memset(stats, 0, sizeof *stats);
    SharedTbStore *stores[TB_ASYNC_MAX_ROUTES] = {0};
    for (size_t i = 0; i < count; i++) {
        if (!routes[i].path || (routes[i].record_size != SHARED_TB_DEFAULT_PACKED_RECORD_SIZE &&
                                routes[i].record_size != SHARED_TB_LARGE_PACKED_RECORD_SIZE)) {
            stats->write_errors++; continue;
        }
        stores[i] = calloc(1, sizeof *stores[i]);
        if (!stores[i]) { stats->write_errors++; continue; }
        if (shared_tb_open_packed_sized(stores[i], routes[i].path, routes[i].record_size)) {
            pthread_mutex_destroy(&stores[i]->lock);
            free(stores[i]); stores[i] = NULL; stats->write_errors++;
        }
    }
    int result = 0;
    for (;;) {
        struct pollfd pfd = {.fd = fd, .events = POLLIN};
        if (poll(&pfd, 1, -1) < 0) { if (errno == EINTR) continue; result = -1; break; }
        unsigned char buffer[sizeof(Header) + TB_ASYNC_MAX_CONTENT];
        struct iovec iov = {buffer, sizeof buffer};
        struct msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1};
        ssize_t n = recvmsg(fd, &msg, MSG_DONTWAIT);
        if (n == 0) break;
        if (n < 0) { if (errno == EINTR || errno == EAGAIN) continue; result = -1; break; }
        stats->received++;
        Header h;
        if ((msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) || (size_t)n < sizeof h) { stats->rejected++; continue; }
        memcpy(&h, buffer, sizeof h);
        if (h.magic != TB_ASYNC_MAGIC || h.route >= count || !h.key_len || !h.payload_len ||
            h.key_len > TB_ASYNC_MAX_CONTENT || h.payload_len > TB_ASYNC_MAX_CONTENT - h.key_len ||
            (size_t)n != sizeof h + h.key_len + h.payload_len) { stats->rejected++; continue; }
        if (!stores[h.route] || h.key_len + h.payload_len > routes[h.route].record_size - 16) {
            stats->rejected++; continue;
        }
        off_t offset; int reused;
        if (shared_tb_intern(stores[h.route], buffer + sizeof h, h.key_len,
                             buffer + sizeof h + h.key_len, h.payload_len, &offset, &reused)) {
            stats->write_errors++;
            shared_tb_close(stores[h.route]); free(stores[h.route]); stores[h.route] = NULL;
        } else stats->stored++;
    }
    for (size_t i = 0; i < count; i++) if (stores[i]) { shared_tb_close(stores[i]); free(stores[i]); }
    return result;
}

#include <fcntl.h>
#include <stddef.h>
#include <sys/stat.h>
#include <sys/un.h>

int tb_async_connect(const char *directory) {
    struct stat dir, sock;
    char path[sizeof(((struct sockaddr_un *)0)->sun_path)];
    if (!directory || snprintf(path, sizeof path, "%s/writer.sock", directory) >= (int)sizeof path) {
        errno = ENAMETOOLONG; return -1;
    }
    if (lstat(directory, &dir) || !S_ISDIR(dir.st_mode) || dir.st_uid != geteuid() ||
        (dir.st_mode & 07777) != 0700 || lstat(path, &sock) || !S_ISSOCK(sock.st_mode) ||
        sock.st_uid != geteuid() || (sock.st_mode & 0777) != 0600) { errno = EACCES; return -1; }
    int fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    memcpy(address.sun_path, path, strlen(path) + 1);
    if (connect(fd, (struct sockaddr *)&address, sizeof address)) { int saved = errno; close(fd); errno = saved; return -1; }
    struct ucred peer; socklen_t size = sizeof peer;
    if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &size) || peer.uid != geteuid()) {
        close(fd); errno = EACCES; return -1;
    }
    return fd;
}

int tb_async_receive_core(int fd, SharedTbStore *store, TbAsyncStats *stats) {
    unsigned char buffer[sizeof(Header) + TB_ASYNC_MAX_CONTENT];
    struct iovec iov = {buffer, sizeof buffer};
    struct msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1};
    ssize_t n = recvmsg(fd, &msg, MSG_DONTWAIT);
    if (n <= 0) return (int)n;
    stats->received++;
    Header h;
    if ((msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) || (size_t)n < sizeof h) { stats->rejected++; return 1; }
    memcpy(&h, buffer, sizeof h);
    if (h.magic != TB_ASYNC_MAGIC || h.route != 0 || !h.key_len || !h.payload_len ||
        h.key_len > TB_ASYNC_MAX_CONTENT || h.payload_len > TB_ASYNC_MAX_CONTENT - h.key_len ||
        (size_t)n != sizeof h + h.key_len + h.payload_len ||
        h.key_len + h.payload_len > store->record_size - 16) { stats->rejected++; return 1; }
    off_t offset; int reused;
    if (shared_tb_intern(store, buffer + sizeof h, h.key_len, buffer + sizeof h + h.key_len,
                         h.payload_len, &offset, &reused)) { stats->write_errors++; return -1; }
    stats->stored++;
    return 1;
}

#include <signal.h>
#include <sys/wait.h>
#include <sys/syscall.h>
#include <time.h>

int tb_async_stop(int process_fd, unsigned timeout_ms, int *wait_status) {
    if (process_fd < 0 || !wait_status || timeout_ms > 10000) { errno = EINVAL; return -1; }
#if !defined(SYS_pidfd_send_signal)
    errno = ENOTSUP; return -1;
#else
    siginfo_t info = {0};
    if (waitid(P_PIDFD, (id_t)process_fd, &info, WEXITED | WNOHANG | WNOWAIT)) return -1;
    if (!info.si_pid && syscall(SYS_pidfd_send_signal, process_fd, SIGTERM, NULL, 0) && errno != ESRCH) return -1;
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) return -1;
    int64_t deadline = (int64_t)t.tv_sec * 1000000000 + t.tv_nsec + (int64_t)timeout_ms * 1000000;
    for (;;) {
        memset(&info, 0, sizeof info);
        if (waitid(P_PIDFD, (id_t)process_fd, &info, WEXITED | WNOHANG)) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (info.si_pid) {
            *wait_status = info.si_code == CLD_EXITED ? (info.si_status << 8) :
                           ((info.si_status & 127) | (info.si_code == CLD_DUMPED ? 128 : 0));
            return 0;
        }
        if (clock_gettime(CLOCK_MONOTONIC, &t)) return -1;
        if ((int64_t)t.tv_sec * 1000000000 + t.tv_nsec >= deadline) break;
        struct timespec pause = {0, 1000000}; nanosleep(&pause, NULL);
    }
    if (syscall(SYS_pidfd_send_signal, process_fd, SIGKILL, NULL, 0) && errno != ESRCH) return -1;
    return 1;
#endif
}
