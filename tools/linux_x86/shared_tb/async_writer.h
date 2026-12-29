// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef IDROID_SHARED_TB_ASYNC_WRITER_H
#define IDROID_SHARED_TB_ASYNC_WRITER_H
#include <stddef.h>
#include <stdint.h>
#include "store.h"
/* Session provides an AF_UNIX SOCK_SEQPACKET pair; writer is separately exec'd.
 * Routes must point into a private trusted directory. */
enum { TB_ASYNC_MAX_ROUTES = 8, TB_ASYNC_MAX_CONTENT = 4080 };
typedef struct { const char *path; size_t record_size; } TbAsyncRoute;
typedef struct { uint64_t received, stored, rejected, write_errors; } TbAsyncStats;
/* -1 (including EAGAIN/EPIPE) means drop persistence; never wait or retry. */
int tb_async_submit(int fd, uint32_t route, const void *key, size_t key_len,
                    const void *payload, size_t payload_len);
/* Writer process only; returns after peer close or fatal socket error. */
int tb_async_serve(int fd, const TbAsyncRoute *routes, size_t count, TbAsyncStats *stats);
/* Connect to writer.sock in an owned 0700 directory; nonblocking, CLOEXEC. */
int tb_async_connect(const char *directory);
/* Stop owned child. 0=reaped with status, 1=deadline expired and SIGKILL
 * requested (caller must reap later; delivery unknown), -1=error. Uses a
 * caller-owned pidfd obtained from the spawn; never signals by numeric PID.
 * If another reaper takes the
 * child, exit status is unavailable and the call fails with ECHILD. */
int tb_async_stop(int process_fd, unsigned timeout_ms, int *wait_status);
/* One core-route datagram. 1 consumed, 0 peer closed, -1 error/EAGAIN. */
int tb_async_receive_core(int fd, SharedTbStore *store, TbAsyncStats *stats);
#endif
