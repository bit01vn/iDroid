/* SPDX-License-Identifier: GPL-3.0-or-later */
#include <sys/prctl.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>

static atomic_int ready, stop;

static void *worker(void *unused)
{
    (void)unused;
    volatile unsigned value = 0;
    atomic_store(&ready, 1);
    while (!atomic_load(&stop)) {
        value++;
    }
    return NULL;
}

int main(int argc, char **argv)
{
    pthread_t thread;
    if (argc != 2 && argc != 3) {
        return 1;
    }
    if (argc == 3) {
        if (pthread_create(&thread, NULL, worker, NULL)) {
            return 3;
        }
        while (!atomic_load(&ready)) {
            sched_yield();
        }
    }
    int named = prctl(PR_SET_NAME, argv[1], 0, 0, 0);
    if (argc == 3) {
        atomic_store(&stop, 1);
        if (pthread_join(thread, NULL)) {
            return 4;
        }
    }
    if (named) {
        return 1;
    }
    volatile unsigned result = 0;
    for (unsigned i = 0; i < 100000; i++) {
        result += i;
    }
    if (result != 704982704u) {
        return 2;
    }
    puts("TCG_CAPACITY_OK");
    return 0;
}
