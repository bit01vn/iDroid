// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "async_writer.h"
#include "store.h"
#include <errno.h>
#include <poll.h>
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
