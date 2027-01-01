// SPDX-License-Identifier: GPL-3.0-or-later
/* Clean-room AArch64 fixture for QEMU F1.6 plugin instrumentation checks. */
#define _GNU_SOURCE
#include <pthread.h>
#include <inttypes.h>
#include <string.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

extern char idroid_chain_loop_a[];
extern char idroid_chain_loop_b[];

__attribute__((noinline)) static uint64_t chain_loop(uint64_t iterations)
{
    register uint64_t counter __asm__("x0") = iterations;
    register uint64_t sum __asm__("x1") = 0;
    __asm__ volatile(
        ".global idroid_chain_loop_a\n"
        "idroid_chain_loop_a:\n"
        "subs x0, x0, #1\n"
        "cbz x0, 2f\n"
        ".global idroid_chain_loop_b\n"
        "idroid_chain_loop_b:\n"
        "add x1, x1, #1\n"
        "b idroid_chain_loop_a\n"
        "2:\n"
        : "+r"(counter), "+r"(sum)
        :
        : "cc");
    return sum;
}

static void *child_thread(void *unused)
{
    (void)unused;
    return (void *)(uintptr_t)0x51;
}

static void *parent_thread(void *unused)
{
    int fd = *(int *)unused;
    char byte;
    ssize_t count = read(fd, &byte, 1);
    if (count < 0) {
        return (void *)(uintptr_t)1;
    }
    return NULL;
}

static int run_child(const char *label, int nested)
{
    pid_t child = fork();
    if (child < 0) {
        perror("fork");
        return 1;
    }
    if (child == 0) {
        pthread_t thread;
        void *value = NULL;
        int rc = pthread_create(&thread, NULL, child_thread, NULL);
        if (rc != 0 || pthread_join(thread, &value) != 0 ||
            value != (void *)(uintptr_t)0x51) {
            _exit(21);
        }
        if (nested) {
            int nested_rc = run_child("nested", 0);
            if (nested_rc != 0) {
                _exit(22);
            }
        }
        dprintf(STDOUT_FILENO, "F1_6_CHILD_THREAD_OK label=%s\n", label);
        _exit(0);
    }
    int status = 0;
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        fprintf(stderr, "child label=%s status=0x%x\n", label, status);
        return 1;
    }
    return 0;
}

static void release_parent_thread(int fd)
{
    ssize_t count = write(fd, "x", 1);
    (void)count;
}

static void *fork_from_worker(void *unused)
{
    (void)unused;
    return (void *)(uintptr_t)(run_child("worker", 0) == 0 ? 0x52 : 1);
}

int main(int argc, char **argv)
{
    const uint64_t iterations = 10000;
    uint64_t result = chain_loop(iterations);
    printf("F1_6_CHAIN expected_a=%" PRIu64 " expected_b=%" PRIu64
           " result=%" PRIu64 " pc_a=%p pc_b=%p\n",
           iterations - 1, iterations - 1, result, (void *)idroid_chain_loop_a,
           (void *)idroid_chain_loop_b);
    fflush(stdout);
    if (argc > 1 && strcmp(argv[1], "--chain-only") == 0) {
        return result == iterations - 1 ? 0 : 10;
    }

    int release_pipe[2];
    pthread_t existing_thread;
    if (pipe(release_pipe) != 0 || pthread_create(&existing_thread, NULL,
                                                   parent_thread, &release_pipe[0]) != 0) {
        return 15;
    }

    if (run_child("primary", 1) != 0 ||
        run_child("multiple-0", 0) != 0 ||
        run_child("multiple-1", 0) != 0 ||
        run_child("multiple-2", 0) != 0) {
        release_parent_thread(release_pipe[1]);
        (void)pthread_join(existing_thread, NULL);
        return 14;
    }

    pthread_t worker;
    void *worker_result = NULL;
    if (pthread_create(&worker, NULL, fork_from_worker, NULL) != 0 ||
        pthread_join(worker, &worker_result) != 0 ||
        worker_result != (void *)(uintptr_t)0x52) {
        release_parent_thread(release_pipe[1]);
        (void)pthread_join(existing_thread, NULL);
        return 17;
    }

    release_parent_thread(release_pipe[1]);
    void *thread_result = NULL;
    (void)pthread_join(existing_thread, &thread_result);
    (void)close(release_pipe[0]);
    (void)close(release_pipe[1]);
    puts("F1_6_PARENT_OK");
    return thread_result == NULL ? 0 : 16;
}
