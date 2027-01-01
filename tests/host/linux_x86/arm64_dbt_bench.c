/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * Synthetic ARM64 DBT benchmark suite.
 * Exercises 8 single-process kernels and an optional multi-process fork workload.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static volatile uint64_t g_sink = 0;

/* 1. Direct branches + integer ALU */
__attribute__((noinline)) static uint64_t bench_int_direct(uint64_t iters) {
    uint64_t a = 1, b = 3, c = 7;
    for (uint64_t i = 0; i < iters; ++i) {
        a = (a * 6364136223846793005ULL + 1442695040888963407ULL) ^ b;
        b += (a >> 17) ^ c;
        c ^= (b << 5) + i;
    }
    return a ^ b ^ c;
}

/* 2. Indirect branches (computed jump / function pointer dispatch) */
typedef uint64_t (*op_fn)(uint64_t, uint64_t);
__attribute__((noinline)) static uint64_t op0(uint64_t x, uint64_t y) { return x + y + 1; }
__attribute__((noinline)) static uint64_t op1(uint64_t x, uint64_t y) { return (x ^ y) * 3; }
__attribute__((noinline)) static uint64_t op2(uint64_t x, uint64_t y) { return (x - y) ^ (y >> 3); }
__attribute__((noinline)) static uint64_t op3(uint64_t x, uint64_t y) { return (x + 17) ^ (y << 2); }

__attribute__((noinline)) static uint64_t bench_indirect(uint64_t iters) {
    static const op_fn tbl[4] = {op0, op1, op2, op3};
    uint64_t acc = 0x123456789abcdef0ULL;
    for (uint64_t i = 0; i < iters; ++i) {
        acc = tbl[(acc + i) & 3ULL](acc, i);
    }
    return acc;
}

/* 3. Function calls & returns */
__attribute__((noinline)) static uint64_t leaf_fn(uint64_t x) {
    return (x * 1103515245ULL + 12345ULL) ^ (x >> 11);
}
__attribute__((noinline)) static uint64_t mid_fn(uint64_t x) {
    return leaf_fn(x + 1) ^ leaf_fn(x + 2);
}
__attribute__((noinline)) static uint64_t bench_calls(uint64_t iters) {
    uint64_t acc = 42;
    for (uint64_t i = 0; i < iters; ++i) {
        acc = mid_fn(acc ^ i);
    }
    return acc;
}

/* 4. Conditional branches (pseudo-random data-dependent) */
__attribute__((noinline)) static uint64_t bench_cond(uint64_t iters) {
    uint64_t rng = 0x9e3779b97f4a7c15ULL, acc = 0;
    for (uint64_t i = 0; i < iters; ++i) {
        rng ^= rng << 13;
        rng ^= rng >> 7;
        rng ^= rng << 17;
        if (rng & 1ULL) {
            acc += rng;
        } else {
            acc ^= (rng >> 1);
        }
    }
    return acc;
}

/* 5. Memory access (strided + pointer-chasing) */
__attribute__((noinline)) static uint64_t bench_mem(uint64_t iters) {
    enum { N = 1 << 16 };
    uint32_t *next = (uint32_t *)malloc(N * sizeof(uint32_t));
    if (!next) {
        return 0;
    }
    for (uint32_t i = 0; i < N; ++i) {
        next[i] = (i * 1103515245U + 12345U) & (N - 1);
    }
    uint32_t idx = 0;
    uint64_t sum = 0;
    for (uint64_t i = 0; i < iters; ++i) {
        idx = next[idx];
        sum += idx;
    }
    free(next);
    return sum;
}

/* 6. SIMD / vectorizable reduction */
__attribute__((noinline)) static uint64_t bench_simd(uint64_t outer) {
    enum { N = 4096 };
    static uint32_t a[N], b[N], c[N];
    for (int i = 0; i < N; ++i) {
        a[i] = (uint32_t)i;
        b[i] = (uint32_t)(i * 3 + 1);
    }
    uint64_t sum = 0;
    for (uint64_t k = 0; k < outer; ++k) {
        for (int i = 0; i < N; ++i) {
            c[i] = a[i] * b[i] + (uint32_t)k;
        }
        sum += c[k & (N - 1)];
    }
    return sum;
}

/* 7. Atomic operations */
__attribute__((noinline)) static uint64_t bench_atomics(uint64_t iters) {
    _Atomic uint64_t ctr = 0;
    for (uint64_t i = 0; i < iters; ++i) {
        __atomic_fetch_add(&ctr, 1, __ATOMIC_SEQ_CST);
    }
    return __atomic_load_n(&ctr, __ATOMIC_SEQ_CST);
}

/* 8. Cold translation: unrolled distinct blocks */
#define COLD_STEP(n)                                                           \
    acc = ((acc + (n)) * 0x9e3779b185ebca87ULL) ^ (acc >> 29);                 \
    if (acc & 1) acc += (n);
#define COLD_10(base)                                                          \
    COLD_STEP(base + 0) COLD_STEP(base + 1) COLD_STEP(base + 2)                \
    COLD_STEP(base + 3) COLD_STEP(base + 4) COLD_STEP(base + 5)                \
    COLD_STEP(base + 6) COLD_STEP(base + 7) COLD_STEP(base + 8)                \
    COLD_STEP(base + 9)
#define COLD_100(base)                                                         \
    COLD_10(base + 0) COLD_10(base + 10) COLD_10(base + 20)                    \
    COLD_10(base + 30) COLD_10(base + 40) COLD_10(base + 50)                   \
    COLD_10(base + 60) COLD_10(base + 70) COLD_10(base + 80)                   \
    COLD_10(base + 90)

__attribute__((noinline)) static uint64_t bench_cold_blocks(uint64_t acc) {
    COLD_100(0) COLD_100(100) COLD_100(200) COLD_100(300) COLD_100(400)
    COLD_100(500) COLD_100(600) COLD_100(700) COLD_100(800) COLD_100(900)
    return acc;
}

static void run_case(const char *name, uint64_t (*fn)(uint64_t), uint64_t arg) {
    double t0 = now_s();
    uint64_t r = fn(arg);
    double dt = now_s() - t0;
    g_sink ^= r;
    printf("%-16s wall=%.6fs sink=%llu\n", name, dt, (unsigned long long)r);
}

static double rusage_cpu_s(const struct rusage *ru) {
    return (double)(ru->ru_utime.tv_sec + ru->ru_stime.tv_sec) +
           (double)(ru->ru_utime.tv_usec + ru->ru_stime.tv_usec) * 1e-6;
}

int main(int argc, char **argv) {
    int procs = (argc > 1) ? atoi(argv[1]) : 1;
    if (procs < 1) {
        fprintf(stderr, "invalid procs count: %d\n", procs);
        return 1;
    }

    int failed = 0;
    double t0 = now_s();
    run_case("cold_blocks", bench_cold_blocks, 1);
    run_case("int_direct", bench_int_direct, 50000000ULL);
    run_case("indirect", bench_indirect, 20000000ULL);
    run_case("calls", bench_calls, 20000000ULL);
    run_case("cond", bench_cond, 30000000ULL);
    run_case("mem", bench_mem, 20000000ULL);
    run_case("simd", bench_simd, 20000ULL);
    run_case("atomics", bench_atomics, 10000000ULL);

    if (procs > 1) {
        const uint64_t child_ind_iters = 5000000ULL;
        const uint64_t child_dir_iters = 10000000ULL;
        int expected_exit =
            (int)((bench_indirect(child_ind_iters) ^ bench_int_direct(child_dir_iters)) & 0x7f);

        pid_t *pids = (pid_t *)calloc((size_t)procs, sizeof(pid_t));
        if (!pids) {
            fprintf(stderr, "calloc failed for %d pids\n", procs);
            return 1;
        }

        double mf0 = now_s();
        int spawned = 0;
        for (int p = 0; p < procs; ++p) {
            pid_t pid = fork();
            if (pid < 0) {
                fprintf(stderr, "fork[%d] failed: %s\n", p, strerror(errno));
                failed = 1;
                break;
            }
            if (pid == 0) {
                uint64_t r = bench_indirect(child_ind_iters) ^ bench_int_direct(child_dir_iters);
                _exit((int)(r & 0x7f));
            }
            pids[spawned++] = pid;
        }

        int ok = 0;
        for (int p = 0; p < spawned; ++p) {
            int status = 0;
            pid_t w;
            do {
                w = waitpid(pids[p], &status, 0);
            } while (w < 0 && errno == EINTR);
            if (w < 0) {
                fprintf(stderr, "waitpid(%ld) failed: %s\n", (long)pids[p], strerror(errno));
                failed = 1;
            } else if (!WIFEXITED(status)) {
                fprintf(stderr, "child %ld did not exit normally (status=0x%x)\n",
                        (long)pids[p], status);
                failed = 1;
            } else if (WEXITSTATUS(status) != expected_exit) {
                fprintf(stderr, "child %ld exit mismatch: got %d expected %d\n",
                        (long)pids[p], WEXITSTATUS(status), expected_exit);
                failed = 1;
            } else {
                ++ok;
            }
        }
        double mf_dt = now_s() - mf0;
        free(pids);
        printf("%-16s wall=%.6fs procs=%d ok=%d expected_exit=%d\n",
               "fork_multi", mf_dt, procs, ok, expected_exit);
    }

    struct rusage ru_self;
    struct rusage ru_child;
    memset(&ru_self, 0, sizeof(ru_self));
    memset(&ru_child, 0, sizeof(ru_child));
    getrusage(RUSAGE_SELF, &ru_self);
    getrusage(RUSAGE_CHILDREN, &ru_child);

    printf("TOTAL wall=%.6fs self_cpu=%.6fs self_maxrss_kb=%ld child_cpu=%.6fs child_maxrss_kb=%ld\n",
           now_s() - t0,
           rusage_cpu_s(&ru_self), ru_self.ru_maxrss,
           rusage_cpu_s(&ru_child), ru_child.ru_maxrss);
    return failed ? 1 : 0;
}
