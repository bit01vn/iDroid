// SPDX-License-Identifier: GPL-3.0-or-later
#define _GNU_SOURCE
#include "async_writer.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t stopping;
static void stop(int signum) { (void)signum; stopping = 1; }
static int64_t now_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (int64_t)t.tv_sec * 1000000000 + t.tv_nsec; }
int main(int argc, char **argv) {
    if (argc != 2 && argc != 3) {
        fprintf(stderr, "usage: writer-daemon PRIVATE_DIRECTORY [ABSOLUTE_CORE_STORE]\n"); return 2;
    }
    int dir = open(argv[1], O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    struct stat d, named;
    if (dir < 0 || fstat(dir, &d) || lstat(argv[1], &named) || !S_ISDIR(d.st_mode) ||
        d.st_uid != geteuid() || (d.st_mode & 07777) != 0700 || d.st_dev != named.st_dev ||
        d.st_ino != named.st_ino || fchdir(dir)) { perror("private directory"); return 1; }
    SharedTbStore *store = calloc(1, sizeof *store);
    if (!store) { perror("store allocation"); close(dir); return 1; }
    int store_dir = -1;
    char *store_path = NULL;
    const char *name = "shared_core.tb";
    if (argc == 3) {
        if (argv[2][0] != '/' || !(store_path = strdup(argv[2]))) {
            fprintf(stderr, "store path must be absolute\n"); free(store); close(dir); return 1;
        }
        char *slash = strrchr(store_path, '/');
        if (!slash || slash == store_path || !slash[1] || !strcmp(slash + 1, ".") || !strcmp(slash + 1, "..")) {
            fprintf(stderr, "invalid store path\n"); free(store_path); free(store); close(dir); return 1;
        }
        *slash = '\0'; name = slash + 1;
        store_dir = open(store_path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        struct stat parent;
        if (store_dir < 0 || fstat(store_dir, &parent) || !S_ISDIR(parent.st_mode) ||
            parent.st_uid != geteuid() || (parent.st_mode & 0022) || fchdir(store_dir)) {
            perror("store parent"); if (store_dir >= 0) close(store_dir);
            free(store_path); free(store); close(dir); return 1;
        }
    }
    int opened = shared_tb_open_packed_recover(store, name, 4096);
    int saved = errno;
    if (store_dir >= 0) close(store_dir);
    free(store_path);
    if (opened) { errno = saved; perror("store"); free(store); close(dir); return 1; }
    if (fchdir(dir)) { perror("socket directory"); shared_tb_close(store); free(store); close(dir); return 1; }
    close(dir);
    int listener = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    struct sockaddr_un address = {.sun_family = AF_UNIX, .sun_path = "writer.sock"};
    mode_t old = umask(0177);
    int bound = listener >= 0 && bind(listener, (struct sockaddr *)&address, sizeof address) == 0;
    umask(old);
    if (!bound) { perror("bind"); return 1; }
    struct stat owned;
    if (lstat("writer.sock", &owned) || listen(listener, 16)) { perror("listen"); return 1; }
    struct sigaction action = {.sa_handler = stop}; sigemptyset(&action.sa_mask);
    sigaction(SIGTERM, &action, NULL); sigaction(SIGINT, &action, NULL);
    struct pollfd fds[33]; fds[0] = (struct pollfd){listener, POLLIN, 0};
    for (int i = 1; i < 33; i++) fds[i].fd = -1;
    TbAsyncStats stats = {0}; int64_t deadline = 0; int budget = 256; int failed = 0;
    fprintf(stderr, "ready\n"); fflush(stderr);
    for (;;) {
        if (stopping && !deadline) { deadline = now_ns() + 100000000; fds[0].events = 0; }
        if (stopping && (now_ns() >= deadline || budget <= 0)) break;
        int rc = poll(fds, 33, stopping ? 0 : 1000);
        if (rc < 0) { if (errno == EINTR) continue; failed = 1; break; }
        if (stopping && rc == 0) break;
        if (!stopping && (fds[0].revents & POLLIN)) {
            int client = accept4(listener, NULL, NULL, SOCK_NONBLOCK | SOCK_CLOEXEC);
            if (client >= 0) {
                struct ucred peer; socklen_t size = sizeof peer; int i;
                for (i = 1; i < 33 && fds[i].fd >= 0; i++);
                if (i == 33 || getsockopt(client, SOL_SOCKET, SO_PEERCRED, &peer, &size) || peer.uid != geteuid()) close(client);
                else fds[i] = (struct pollfd){client, POLLIN, 0};
            }
        }
        for (int i = 1; i < 33; i++) if (fds[i].fd >= 0 && fds[i].revents) {
            uint64_t previous_errors = stats.write_errors;
            int got = tb_async_receive_core(fds[i].fd, store, &stats);
            if (stats.write_errors != previous_errors) failed = 1;
            if (stopping) budget--;
            if (got == 0 || (got < 0 && errno != EAGAIN && errno != EINTR)) {
                if (got < 0) failed = 1;
                close(fds[i].fd); fds[i].fd = -1;
            }
        }
        if (failed) break;
    }
    for (int i = 1; i < 33; i++) if (fds[i].fd >= 0) close(fds[i].fd);
    close(listener); shared_tb_close(store); free(store);
    struct stat current;
    if (!lstat("writer.sock", &current) && current.st_dev == owned.st_dev && current.st_ino == owned.st_ino) unlink("writer.sock");
    fprintf(stderr, "received=%llu stored=%llu rejected=%llu errors=%llu loss_possible=1\n",
            (unsigned long long)stats.received, (unsigned long long)stats.stored,
            (unsigned long long)stats.rejected, (unsigned long long)stats.write_errors);
    return failed ? 1 : 0;
}
