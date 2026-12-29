// SPDX-License-Identifier: GPL-3.0-or-later
// Exercise concurrent lookups and publications against one real store.
#include "tools/linux_x86/shared_tb/store.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static SharedTbStore *store;
static atomic_int done;
static atomic_int saw_first;
static pthread_barrier_t start;
static void *writer(void *unused) {
    (void)unused;
    pthread_barrier_wait(&start);
    for (int i = 0; i < 2000; ++i) {
        char key[32], value[32]; off_t offset, duplicate; int reused;
        int n = snprintf(key, sizeof key, "key-%d", i);
        int m = snprintf(value, sizeof value, "value-%d", i);
        assert(shared_tb_intern(store, key, n, value, m, &offset, &reused) == 0);
        assert(!reused);
        assert(shared_tb_intern(store, key, n, value, m, &duplicate, &reused) == 0);
        assert(reused && duplicate == offset);
        if (i == 0) while (!atomic_load(&saw_first)) sched_yield();
    }
    atomic_store(&done, 1);
    return NULL;
}
static void *reader(void *unused) {
    (void)unused;
    pthread_barrier_wait(&start);
    do {
        for (int i = 0; i < 2000; ++i) {
            char key[32], expected[32], value[32]; size_t length; off_t offset;
            int n = snprintf(key, sizeof key, "key-%d", i);
            int m = snprintf(expected, sizeof expected, "value-%d", i);
            int rc = shared_tb_find(store, key, n, value, sizeof value, &length, &offset);
            if (rc == 0) {
                assert(length == (size_t)m && !memcmp(value, expected, length));
                if (i == 0) atomic_store(&saw_first, 1);
            }
            else assert(errno == ENOENT);
        }
    } while (!atomic_load(&done));
    return NULL;
}
int main(void) {
    char path[] = "/tmp/idroid-store-concurrency-XXXXXX";
    int fd = mkstemp(path); assert(fd >= 0); close(fd);
    store = calloc(1, sizeof *store); assert(store);
    assert(shared_tb_open_packed(store, path) == 0);
    pthread_t w, a, b;
    assert(pthread_barrier_init(&start, NULL, 3) == 0);
    assert(pthread_create(&w, NULL, writer, NULL) == 0);
    assert(pthread_create(&a, NULL, reader, NULL) == 0);
    assert(pthread_create(&b, NULL, reader, NULL) == 0);
    assert(pthread_join(w, NULL) == 0);
    assert(pthread_join(a, NULL) == 0);
    assert(pthread_join(b, NULL) == 0);
    pthread_barrier_destroy(&start);
    char data[32]; size_t length; off_t offset;
    assert(shared_tb_find(store, "key-0", 5, data, 1, &length, &offset) == -1 && errno == ENOSPC);
    assert(shared_tb_find(store, "key-0", 5, data, sizeof data, &length, &offset) == 0);
    assert(shared_tb_find(store, "absent", 6, data, sizeof data, &length, &offset) == -1 && errno == ENOENT);
    shared_tb_close(store); free(store); unlink(path);
    puts("shared_tb_concurrency: ok");
    return 0;
}
