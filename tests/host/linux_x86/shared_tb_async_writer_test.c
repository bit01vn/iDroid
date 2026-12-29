// SPDX-License-Identifier: GPL-3.0-or-later
#define _GNU_SOURCE
#include "tools/linux_x86/shared_tb/async_writer.h"
#include "tools/linux_x86/shared_tb/store.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static void saturation(void) {
    int fd[2], size = 4096;
    assert(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, fd) == 0);
    assert(setsockopt(fd[0], SOL_SOCKET, SO_SNDBUF, &size, sizeof size) == 0);
    char payload[1024] = {0};
    int sent = 0;
    while (tb_async_submit(fd[0], 0, "k", 1, payload, sizeof payload) == 0) sent++;
    assert(sent > 0 && (errno == EAGAIN || errno == EWOULDBLOCK));
    close(fd[1]);
    assert(tb_async_submit(fd[0], 0, "k", 1, "v", 1) == -1 &&
           (errno == EPIPE || errno == ECONNRESET));
    close(fd[0]);
}
static atomic_int sender_started, sender_release;
static void *sender(void *arg) {
    int fd = *(int *)arg;
    atomic_store(&sender_started, 1);
    for (int i = 0; i < 20; i++) {
        int rc = tb_async_submit(fd, 0, "duplicate", 9, "payload", 7);
        assert(rc == 0 || errno == EAGAIN || errno == EWOULDBLOCK);
    }
    while (!atomic_load(&sender_release)) sched_yield();
    return NULL;
}
static void process_test(void) {
    char dir[] = "/tmp/idroid-async-test-XXXXXX"; assert(mkdtemp(dir));
    char path[256]; snprintf(path, sizeof path, "%s/store", dir);
    int fd[2], results[2];
    assert(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, fd) == 0);
    assert(pipe(results) == 0);
    char key[] = "key", value[] = "original";
    assert(tb_async_submit(fd[0], 0, key, 3, value, 8) == 0);
    memset(key, 'x', 3); memset(value, 'x', 8);
    pid_t writer = fork(); assert(writer >= 0);
    if (!writer) {
        close(fd[0]); close(results[0]);
        TbAsyncRoute routes[] = {{path, 4096}, {"/no-such-idroid-directory/store", 4096}};
        TbAsyncStats stats; int rc = tb_async_serve(fd[1], routes, 2, &stats);
        assert(write(results[1], &stats, sizeof stats) == sizeof stats);
        _exit(rc ? 1 : 0);
    }
    close(fd[1]); close(results[1]);
    assert(tb_async_submit(fd[0], 0, "key", 3, "original", 8) == 0);
    assert(tb_async_submit(fd[0], 0, "key", 3, "different", 9) == 0);
    assert(tb_async_submit(fd[0], 1, "key", 3, "drop", 4) == 0);
    pthread_t thread; assert(pthread_create(&thread, NULL, sender, &fd[0]) == 0);
    while (!atomic_load(&sender_started)) sched_yield();
    pid_t child = fork(); assert(child >= 0);
    if (!child) {
        int rc = tb_async_submit(fd[0], 0, "child", 5, "afterfork", 9);
        close(fd[0]); _exit(rc != 0);
    }
    int status; assert(waitpid(child, &status, 0) == child && WIFEXITED(status) && !WEXITSTATUS(status));
    atomic_store(&sender_release, 1);
    assert(pthread_join(thread, NULL) == 0); close(fd[0]);
    TbAsyncStats stats; assert(read(results[0], &stats, sizeof stats) == sizeof stats); close(results[0]);
    assert(waitpid(writer, &status, 0) == writer && WIFEXITED(status) && !WEXITSTATUS(status));
    assert(stats.write_errors == 1 && stats.rejected >= 1 && stats.stored >= 4);
    SharedTbStore *store = calloc(1, sizeof *store); assert(store);
    assert(shared_tb_open_packed_sized(store, path, 4096) == 0);
    char out[32]; size_t len; off_t offset;
    assert(shared_tb_find(store, "key", 3, out, sizeof out, &len, &offset) == 0);
    assert(len == 8 && !memcmp(out, "original", 8));
    assert(shared_tb_find(store, "child", 5, out, sizeof out, &len, &offset) == 0);
    assert(len == 9 && !memcmp(out, "afterfork", 9));
    struct stat st; assert(fstat(store->fd, &st) == 0);
    assert(st.st_size == 4096 * 5); /* three distinct keys/payloads + duplicate key */
    shared_tb_close(store); free(store); unlink(path); rmdir(dir);
    assert(tb_async_submit(-1, 0, "x", 1, "x", 1) == -1 && errno == EBADF);
}
static void malformed(void) {
    char dir[] = "/tmp/idroid-async-bad-XXXXXX"; assert(mkdtemp(dir));
    char path[256]; snprintf(path, sizeof path, "%s/store", dir);
    int fd[2], results[2]; assert(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, fd) == 0);
    assert(pipe(results) == 0);
    pid_t worker = fork(); assert(worker >= 0);
    if (!worker) {
        close(fd[0]); close(results[0]);
        TbAsyncRoute routes[] = {{path, 2048}}; TbAsyncStats stats;
        int rc = tb_async_serve(fd[1], routes, 1, &stats);
        assert(write(results[1], &stats, sizeof stats) == sizeof stats);
        _exit(rc ? 1 : 0);
    }
    close(fd[1]); close(results[1]);
    char huge[5000] = {0}; assert(send(fd[0], huge, sizeof huge, 0) == sizeof huge);
    assert(send(fd[0], "bad", 3, 0) == 3);
    char byte = 'x'; struct iovec iov = {&byte, 1};
    union { struct cmsghdr align; char data[CMSG_SPACE(sizeof(int))]; } control = {0};
    struct msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1, .msg_control = control.data,
                         .msg_controllen = sizeof control.data};
    struct cmsghdr *cmsg = CMSG_FIRSTHDR(&msg); cmsg->cmsg_level = SOL_SOCKET;
    cmsg->cmsg_type = SCM_RIGHTS; cmsg->cmsg_len = CMSG_LEN(sizeof(int));
    memcpy(CMSG_DATA(cmsg), &fd[0], sizeof(int)); assert(sendmsg(fd[0], &msg, 0) == 1);
    char too_large[2200] = {0};
    assert(tb_async_submit(fd[0], 0, "a", 1, too_large, sizeof too_large) == 0);
    assert(tb_async_submit(fd[0], 0, "a", 1, "b", 1) == 0); close(fd[0]);
    TbAsyncStats stats; assert(read(results[0], &stats, sizeof stats) == sizeof stats); close(results[0]);
    int status; assert(waitpid(worker, &status, 0) == worker && WIFEXITED(status) && !WEXITSTATUS(status));
    assert(stats.received == 5 && stats.rejected == 4 && stats.stored == 1);
    unlink(path); rmdir(dir);
}
static void write_failure(void) {
    char dir[] = "/tmp/idroid-async-failure-XXXXXX"; assert(mkdtemp(dir));
    char path[256]; snprintf(path, sizeof path, "%s/store", dir);
    SharedTbStore *initial = calloc(1, sizeof *initial); assert(initial);
    assert(shared_tb_open_packed_sized(initial, path, 4096) == 0);
    shared_tb_close(initial); free(initial);
    int fd[2], results[2]; assert(socketpair(AF_UNIX, SOCK_SEQPACKET, 0, fd) == 0);
    assert(pipe(results) == 0);
    pid_t worker = fork(); assert(worker >= 0);
    if (!worker) {
        close(fd[0]); close(results[0]);
        signal(SIGXFSZ, SIG_IGN);
        struct rlimit limit = {4096, 4096}; assert(setrlimit(RLIMIT_FSIZE, &limit) == 0);
        TbAsyncRoute routes[] = {{path, 4096}}; TbAsyncStats stats;
        int rc = tb_async_serve(fd[1], routes, 1, &stats);
        assert(write(results[1], &stats, sizeof stats) == sizeof stats);
        _exit(rc ? 1 : 0);
    }
    close(fd[1]); close(results[1]);
    assert(tb_async_submit(fd[0], 0, "a", 1, "x", 1) == 0);
    assert(tb_async_submit(fd[0], 0, "b", 1, "y", 1) == 0);
    close(fd[0]);
    TbAsyncStats stats; assert(read(results[0], &stats, sizeof stats) == sizeof stats); close(results[0]);
    int status; assert(waitpid(worker, &status, 0) == worker && WIFEXITED(status) && !WEXITSTATUS(status));
    assert(stats.write_errors == 1 && stats.rejected == 1 && stats.stored == 0);
    struct stat st; assert(stat(path, &st) == 0 && st.st_size == 4096);
    unlink(path); rmdir(dir);
}
int main(void) { alarm(15); saturation(); process_test(); malformed(); write_failure(); puts("shared_tb_async_writer: ok"); }
