// SPDX-License-Identifier: GPL-3.0-or-later
// Fork while other guest threads execute and the external TB writer may be busy.
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdint.h>
#include <sys/wait.h>
#include <unistd.h>

static atomic_int running, finished, signals_seen;
static volatile unsigned results[4];
static void on_signal(int sig) { (void)sig; atomic_fetch_add(&signals_seen, 1); }
__attribute__((noinline)) static unsigned work(unsigned n) { return (n * 17u + 3u) ^ 0x12u; }
static void *worker(void *unused) {
    unsigned index = (unsigned)(uintptr_t)unused;
    atomic_fetch_add(&running, 1);
    unsigned n = 0;
    while (!atomic_load(&finished)) { n = work(n); results[index] = n; sched_yield(); }
    return NULL;
}
int main(void) {
    signal(SIGUSR1, on_signal);
    pthread_t t[4];
    for (int i = 0; i < 4; i++) if (pthread_create(&t[i], NULL, worker, (void *)(uintptr_t)i)) return 1;
    while (atomic_load(&running) != 4) sched_yield();
    for (int i = 0; i < 20; i++) {
        pid_t p = fork(); if (p < 0) return 2;
        if (!p) {
            pid_t grandchild = fork();
            if (grandchild < 0) _exit(7);
            if (!grandchild) _exit(work(9) != ((9u * 17u + 3u) ^ 0x12u));
            int nested;
            if (waitpid(grandchild, &nested, 0) != grandchild || !WIFEXITED(nested) || WEXITSTATUS(nested)) _exit(8);
            _exit(0);
        }
        int status; if (waitpid(p, &status, 0) != p || !WIFEXITED(status) || WEXITSTATUS(status)) return 3;
        if (kill(getpid(), SIGUSR1)) return 4;
        usleep(10000); /* leave time to stop the external writer while threads run */
    }
    atomic_store(&finished, 1);
    for (int i = 0; i < 4; i++) if (pthread_join(t[i], NULL)) return 5;
    if (atomic_load(&signals_seen) != 20) return 6;
    puts("ASYNC_FORK_THREADS_OK"); return 0;
}
