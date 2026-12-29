// SPDX-License-Identifier: GPL-3.0-or-later
#include <stdint.h>
#include <pthread.h>
#include <stdio.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

typedef int (*fixture_fn)(void);
static pthread_barrier_t barrier;

static void *run_thread(void *arg) {
    fixture_fn f = (fixture_fn)arg;
    pthread_barrier_wait(&barrier);
    for (unsigned i = 0; i < 10000; ++i) {
        if (f() != 2) return (void *)1;
    }
    return NULL;
}

static int install(uint32_t *code, unsigned value) {
    if (mprotect(code, 4096, PROT_READ | PROT_WRITE)) return -1;
    code[0] = 0x52800000u | (value << 5); /* mov w0, #value */
    code[1] = 0xd65f03c0u; /* ret */
    __builtin___clear_cache((char *)code, (char *)code + 8);
    return mprotect(code, 4096, PROT_READ | PROT_EXEC);
}

int main(void) {
    uint32_t *code = mmap(NULL, 4096, PROT_READ | PROT_WRITE,
                          MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (code == MAP_FAILED || install(code, 1)) return 1;
    fixture_fn f = (fixture_fn)code;
    if (f() != 1 || install(code, 2) || f() != 2) return 2;
    pid_t child = fork();
    if (child < 0) return 3;
    if (!child) _exit(install(code, 3) || f() != 3);
    int status;
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) ||
        WEXITSTATUS(status) || f() != 2) return 4;
    pthread_t threads[4];
    if (pthread_barrier_init(&barrier, NULL, 4)) return 6;
    for (unsigned i = 0; i < 4; ++i)
        if (pthread_create(&threads[i], NULL, run_thread, (void *)f)) return 7;
    for (unsigned i = 0; i < 4; ++i) {
        void *result;
        if (pthread_join(threads[i], &result) || result) return 8;
    }
    pthread_barrier_destroy(&barrier);
    if (munmap(code, 4096)) return 5;
    puts("SHARED_TB_SMC_FORK_OK");
    return 0;
}
