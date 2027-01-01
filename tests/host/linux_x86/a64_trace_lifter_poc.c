/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * Milestone F1 Real-Decoder PoC: Automatic AArch64 -> x86_64 Cross-Block Trace Lifter.
 * Uses a64_trace_lifter.h to lift raw AArch64 32-bit machine instructions and
 * benchmark execution on GuestState.
 */
#define _GNU_SOURCE
#include "a64_trace_lifter.h"

#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

/* Raw AArch64 machine code from aarch64-linux-gnu-gcc -O2 for bench_int_direct & leaf_fn/mid_fn/bench_calls */
static const uint32_t kA64Code[] = {
    /* 0x400af0: bench_int_direct */
    0xb4000340, 0xd28fe5a7, 0xd29029e6, 0xf2a992a7, 0xf2beece6, 0xf2de85a7, 0xf2cf6fc6, 0xd2800003,
    0xd28000e4, 0xd2800062, 0xd2800021, 0xf2eb0a27, 0xf2e280a6, 0xd503201f, 0x9b071821, 0xca020021,
    0xca414485, 0x8b050042, 0x8b021465, 0x91000463, 0xca050084, 0xeb03001f, 0x54ffff01, 0xca020020,
    0xca040000, 0xd65f03c0, 0xd28000a0, 0xd65f03c0,
};

int main(void) {
    /* Allocate guest code buffer at base 0x400af0..0x400cbc */
    uint32_t code_img[128];
    for (int i = 0; i < 128; ++i) code_img[i] = 0xd503201fU;
    memcpy(code_img, kA64Code, sizeof(kA64Code));
    /* Place leaf_fn at 0x400c24 -> index (0x400c24-0x400af0)/4 = 77 */
    const uint32_t leaf[] = {0xd289cda1, 0xd2860722, 0xf2a838c1, 0x9b010801, 0xca402c20, 0xd65f03c0};
    memcpy(&code_img[(0x400c24 - 0x400af0) / 4], leaf, sizeof(leaf));
    /* Place mid_fn at 0x400c40 -> index 84 */
    const uint32_t mid[] = {
        0xa9bf7bfd, 0xaa0003e3, 0x91000400, 0x910003fd, 0x97fffff5, 0xaa0003e1,
        0x91000860, 0xaa0103e3, 0x97fffff1, 0xca000060, 0xa8c17bfd, 0xd65f03c0
    };
    memcpy(&code_img[(0x400c40 - 0x400af0) / 4], mid, sizeof(mid));
    /* Place bench_calls at 0x400c70 -> index 96 */
    const uint32_t calls[] = {
        0xb40001a0, 0xa9bf7bfd, 0xaa0003e5, 0xd2800004, 0xd2800540, 0x910003fd,
        0xca040000, 0x91000484, 0x97ffffec, 0xeb0400bf, 0x54ffff81, 0xa8c17bfd,
        0xd65f03c0, 0xd2800540, 0xd65f03c0
    };
    memcpy(&code_img[(0x400c70 - 0x400af0) / 4], calls, sizeof(calls));

    uint8_t *jit = mmap(NULL, 8192, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (jit == MAP_FAILED) return 1;
    size_t jit_len = 0;

    double c0 = now_s();
    size_t off_int = jit_len;
    TraceCompileResult r1 = lift_a64_trace(code_img, 0x400af0, 128, 0x400af0, jit, 8192, &jit_len, 128);
    if (r1.status != TRACE_OK) return 2;
    size_t off_calls = jit_len;
    TraceCompileResult r2 = lift_a64_trace(code_img, 0x400af0, 128, 0x400c70, jit, 8192, &jit_len, 128);
    if (r2.status != TRACE_OK) return 3;
    if (mprotect(jit, 8192, PROT_READ | PROT_EXEC) != 0) return 4;
    double compile_us = (now_s() - c0) * 1e6;

    uint8_t gstack[4096];
    GuestState gs;
    typedef void (*trace_fn)(GuestState *);

    memset(&gs, 0, sizeof(gs));
    gs.x[0] = 50000000ULL;
    gs.x[31] = (uint64_t)(uintptr_t)(gstack + sizeof(gstack) - 64);
    double t0 = now_s();
    ((trace_fn)(jit + off_int))(&gs);
    double dt_int = now_s() - t0;
    uint64_t r_int = gs.x[0];

    memset(&gs, 0, sizeof(gs));
    gs.x[0] = 20000000ULL;
    gs.x[31] = (uint64_t)(uintptr_t)(gstack + sizeof(gstack) - 64);
    t0 = now_s();
    ((trace_fn)(jit + off_calls))(&gs);
    double dt_calls = now_s() - t0;
    uint64_t r_calls = gs.x[0];

    printf("A64_LIFTER compile_us=%.2f code_bytes=%zu\n", compile_us, jit_len);
    printf("int_direct wall=%.6fs sink=%llu (expected=2888083599831454280)\n", dt_int, (unsigned long long)r_int);
    printf("calls      wall=%.6fs sink=%llu (expected=3251623861)\n", dt_calls, (unsigned long long)r_calls);
    if (r_int != 2888083599831454280ULL || r_calls != 3251623861ULL) return 5;
    printf("A64_LIFTER_OK\n");
    munmap(jit, 8192);
    return 0;
}
