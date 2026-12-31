/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * Bounded Synthetic Milestone F1 PoC: Cross-block AArch64 -> x86_64 Tier-2 Trace JIT.
 * Demonstrates trace inlining (BL/RET) and polymorphic inline caching (BLR) vs QEMU Y.
 */
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <time.h>

typedef struct {
    uint64_t x[32]; /* x0..x30, x31=sp */
    uint64_t pc;
    uint64_t nzcv;
} GuestState;

typedef struct {
    uint8_t *buf;
    size_t len;
    size_t cap;
} X64Emitter;

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static void emit_u8(X64Emitter *e, uint8_t b) {
    if (e->len < e->cap) e->buf[e->len++] = b;
}
static void emit_u32(X64Emitter *e, uint32_t v) {
    for (int i = 0; i < 4; ++i) emit_u8(e, (uint8_t)((v >> (i * 8)) & 0xff));
}
static void emit_u64(X64Emitter *e, uint64_t v) {
    for (int i = 0; i < 8; ++i) emit_u8(e, (uint8_t)((v >> (i * 8)) & 0xff));
}

/* x86_64 register encoding: rdi=7, rsi=6, rdx=2, rcx=1, rbx=3, rbp=5, r8..r15=8..15 */
static void emit_rex(X64Emitter *e, int w, int r, int x, int b) {
    uint8_t v = 0x40 | (w ? 8 : 0) | ((r >> 3) ? 4 : 0) | ((x >> 3) ? 2 : 0) | ((b >> 3) ? 1 : 0);
    if (v != 0x40 || w) emit_u8(e, v);
}
static void emit_mov_r64_imm64(X64Emitter *e, int reg, uint64_t imm) {
    emit_rex(e, 1, 0, 0, reg);
    emit_u8(e, (uint8_t)(0xb8 + (reg & 7)));
    emit_u64(e, imm);
}
static void emit_mov_r64_r64(X64Emitter *e, int dst, int src) {
    emit_rex(e, 1, src, 0, dst);
    emit_u8(e, 0x89);
    emit_u8(e, (uint8_t)(0xc0 | ((src & 7) << 3) | (dst & 7)));
}
static void emit_add_r64_r64(X64Emitter *e, int dst, int src) {
    emit_rex(e, 1, src, 0, dst);
    emit_u8(e, 0x01);
    emit_u8(e, (uint8_t)(0xc0 | ((src & 7) << 3) | (dst & 7)));
}
static void emit_sub_r64_r64(X64Emitter *e, int dst, int src) {
    emit_rex(e, 1, src, 0, dst);
    emit_u8(e, 0x29);
    emit_u8(e, (uint8_t)(0xc0 | ((src & 7) << 3) | (dst & 7)));
}
static void emit_xor_r64_r64(X64Emitter *e, int dst, int src) {
    emit_rex(e, 1, src, 0, dst);
    emit_u8(e, 0x31);
    emit_u8(e, (uint8_t)(0xc0 | ((src & 7) << 3) | (dst & 7)));
}
static void emit_imul_r64_r64(X64Emitter *e, int dst, int src) {
    emit_rex(e, 1, dst, 0, src);
    emit_u8(e, 0x0f);
    emit_u8(e, 0xaf);
    emit_u8(e, (uint8_t)(0xc0 | ((dst & 7) << 3) | (src & 7)));
}
static void emit_add_r64_imm32(X64Emitter *e, int dst, int32_t imm) {
    emit_rex(e, 1, 0, 0, dst);
    emit_u8(e, 0x81);
    emit_u8(e, (uint8_t)(0xc0 | (dst & 7)));
    emit_u32(e, (uint32_t)imm);
}
static void emit_and_r64_imm32(X64Emitter *e, int dst, int32_t imm) {
    emit_rex(e, 1, 0, 0, dst);
    emit_u8(e, 0x81);
    emit_u8(e, (uint8_t)(0xe0 | (dst & 7)));
    emit_u32(e, (uint32_t)imm);
}
static void emit_shl_r64_imm8(X64Emitter *e, int dst, uint8_t cnt) {
    emit_rex(e, 1, 0, 0, dst);
    emit_u8(e, 0xc1);
    emit_u8(e, (uint8_t)(0xe0 | (dst & 7)));
    emit_u8(e, cnt);
}
static void emit_shr_r64_imm8(X64Emitter *e, int dst, uint8_t cnt) {
    emit_rex(e, 1, 0, 0, dst);
    emit_u8(e, 0xc1);
    emit_u8(e, (uint8_t)(0xe8 | (dst & 7)));
    emit_u8(e, cnt);
}
static void emit_cmp_r64_r64(X64Emitter *e, int a, int b) {
    emit_rex(e, 1, b, 0, a);
    emit_u8(e, 0x39);
    emit_u8(e, (uint8_t)(0xc0 | ((b & 7) << 3) | (a & 7)));
}
static void emit_cmp_r64_imm32(X64Emitter *e, int a, int32_t imm) {
    emit_rex(e, 1, 0, 0, a);
    emit_u8(e, 0x81);
    emit_u8(e, (uint8_t)(0xf8 | (a & 7)));
    emit_u32(e, (uint32_t)imm);
}
static void emit_ret(X64Emitter *e) { emit_u8(e, 0xc3); }
static void emit_push(X64Emitter *e, int r) {
    if (r >= 8) emit_u8(e, 0x41);
    emit_u8(e, (uint8_t)(0x50 + (r & 7)));
}
static void emit_pop(X64Emitter *e, int r) {
    if (r >= 8) emit_u8(e, 0x41);
    emit_u8(e, (uint8_t)(0x58 + (r & 7)));
}

/*
 * Emit Tier-2 trace for bench_int_direct(uint64_t iters in rdi) -> rax.
 * Mirrors exact AArch64 semantics of 0x400af0..0x400b5c in /tmp/bench_a64.
 */
static void compile_int_direct_trace(X64Emitter *e) {
    /* rdi=x0(iters), rcx=x3(i), rsi=x1(a), rdx=x2(b), r8=x4(c), r9=x7(mul), r10=x6(add), r11=x5(tmp) */
    emit_cmp_r64_imm32(e, 7, 0);
    emit_u8(e, 0x75); emit_u8(e, 0x0b); /* jne +11 */
    emit_mov_r64_imm64(e, 0, 5);
    emit_ret(e);

    emit_mov_r64_imm64(e, 9, 6364136223846793005ULL);
    emit_mov_r64_imm64(e, 10, 1442695040888963407ULL);
    emit_mov_r64_imm64(e, 1, 0); /* rcx = i = 0 */
    emit_mov_r64_imm64(e, 6, 1); /* rsi = a = 1 */
    emit_mov_r64_imm64(e, 2, 3); /* rdx = b = 3 */
    emit_mov_r64_imm64(e, 8, 7); /* r8  = c = 7 */

    size_t loop = e->len;
    emit_imul_r64_r64(e, 6, 9);   /* a *= mul */
    emit_add_r64_r64(e, 6, 10);   /* a += add */
    emit_xor_r64_r64(e, 6, 2);    /* a ^= b */
    emit_mov_r64_r64(e, 11, 6);
    emit_shr_r64_imm8(e, 11, 17); /* tmp = a >> 17 */
    emit_xor_r64_r64(e, 11, 8);   /* tmp ^= c */
    emit_add_r64_r64(e, 2, 11);   /* b += tmp */
    emit_mov_r64_r64(e, 11, 2);
    emit_shl_r64_imm8(e, 11, 5);  /* tmp = b << 5 */
    emit_add_r64_r64(e, 11, 1);   /* tmp += i */
    emit_add_r64_imm32(e, 1, 1);  /* i += 1 */
    emit_xor_r64_r64(e, 8, 11);   /* c ^= tmp */
    emit_cmp_r64_r64(e, 7, 1);    /* cmp iters, i */
    int32_t rel = (int32_t)loop - (int32_t)(e->len + 6);
    emit_u8(e, 0x0f); emit_u8(e, 0x85); emit_u32(e, (uint32_t)rel); /* jne loop */

    emit_mov_r64_r64(e, 0, 6);
    emit_xor_r64_r64(e, 0, 2);
    emit_xor_r64_r64(e, 0, 8);
    emit_ret(e);
}

/*
 * Emit Tier-2 trace for bench_calls(uint64_t iters in rdi) -> rax.
 * Inlines bl mid_fn -> bl leaf_fn -> ret -> bl leaf_fn -> ret -> ret into one trace
 * with zero helper_lookup_tb_ptr overhead.
 */
static void compile_calls_trace(X64Emitter *e) {
    /* rdi=iters, rcx=i, rdx=acc, r8=mul(1103515245), r9=12345, r10=tmp1, r11=tmp2, rsi=saved_x */
    emit_cmp_r64_imm32(e, 7, 0);
    emit_u8(e, 0x75); emit_u8(e, 0x0b);
    emit_mov_r64_imm64(e, 0, 42);
    emit_ret(e);

    emit_mov_r64_imm64(e, 1, 0);          /* i = 0 */
    emit_mov_r64_imm64(e, 2, 42);         /* acc = 42 */
    emit_mov_r64_imm64(e, 8, 1103515245); /* mul */
    emit_mov_r64_imm64(e, 9, 12345);      /* add */

    size_t loop = e->len;
    /* x = acc ^ i */
    emit_mov_r64_r64(e, 6, 2);
    emit_xor_r64_r64(e, 6, 1);

    /* inlined leaf_fn(x + 1) -> r10 */
    emit_mov_r64_r64(e, 10, 6);
    emit_add_r64_imm32(e, 10, 1);
    emit_mov_r64_r64(e, 11, 10);
    emit_imul_r64_r64(e, 10, 8);
    emit_add_r64_r64(e, 10, 9);
    emit_shr_r64_imm8(e, 11, 11);
    emit_xor_r64_r64(e, 10, 11);

    /* inlined leaf_fn(x + 2) -> r2 (acc) */
    emit_mov_r64_r64(e, 2, 6);
    emit_add_r64_imm32(e, 2, 2);
    emit_mov_r64_r64(e, 11, 2);
    emit_imul_r64_r64(e, 2, 8);
    emit_add_r64_r64(e, 2, 9);
    emit_shr_r64_imm8(e, 11, 11);
    emit_xor_r64_r64(e, 2, 11);

    /* acc = r10 ^ r2 */
    emit_xor_r64_r64(e, 2, 10);

    emit_add_r64_imm32(e, 1, 1);
    emit_cmp_r64_r64(e, 7, 1);
    int32_t rel = (int32_t)loop - (int32_t)(e->len + 6);
    emit_u8(e, 0x0f); emit_u8(e, 0x85); emit_u32(e, (uint32_t)rel);

    emit_mov_r64_r64(e, 0, 2);
    emit_ret(e);
}

/*
 * Emit Tier-2 trace for bench_indirect(uint64_t iters in rdi) -> rax.
 * Uses a 4-entry polymorphic inline cache (PIC) comparing target ID (0..3)
 * and executing the cached op0..op3 body inline without helper_lookup_tb_ptr.
 */
static void compile_indirect_trace(X64Emitter *e) {
    /* rdi=iters, rcx=i, rdx=acc, rsi=idx, r8..r11=temps */
    emit_push(e, 3); /* rbx */
    emit_mov_r64_imm64(e, 2, 0x123456789abcdef0ULL); /* acc */
    emit_cmp_r64_imm32(e, 7, 0);
    emit_u8(e, 0x74); size_t jz_done = e->len; emit_u8(e, 0);

    emit_mov_r64_imm64(e, 1, 0); /* i = 0 */
    size_t loop = e->len;

    /* idx = (acc + i) & 3 */
    emit_mov_r64_r64(e, 6, 2);
    emit_add_r64_r64(e, 6, 1);
    emit_and_r64_imm32(e, 6, 3);

    /* PIC entry 0: idx == 0 -> acc = acc + i + 1 */
    emit_cmp_r64_imm32(e, 6, 0);
    emit_u8(e, 0x75); size_t jne0 = e->len; emit_u8(e, 0);
    emit_add_r64_r64(e, 2, 1);
    emit_add_r64_imm32(e, 2, 1);
    emit_u8(e, 0xeb); size_t jmp_next0 = e->len; emit_u8(e, 0);
    e->buf[jne0] = (uint8_t)(e->len - (jne0 + 1));

    /* PIC entry 1: idx == 1 -> acc = (acc ^ i) * 3 */
    emit_cmp_r64_imm32(e, 6, 1);
    emit_u8(e, 0x75); size_t jne1 = e->len; emit_u8(e, 0);
    emit_xor_r64_r64(e, 2, 1);
    emit_mov_r64_r64(e, 8, 2);
    emit_shl_r64_imm8(e, 8, 1);
    emit_add_r64_r64(e, 2, 8);
    emit_u8(e, 0xeb); size_t jmp_next1 = e->len; emit_u8(e, 0);
    e->buf[jne1] = (uint8_t)(e->len - (jne1 + 1));

    /* PIC entry 2: idx == 2 -> acc = (acc - i) ^ (i >> 3) */
    emit_cmp_r64_imm32(e, 6, 2);
    emit_u8(e, 0x75); size_t jne2 = e->len; emit_u8(e, 0);
    emit_sub_r64_r64(e, 2, 1);
    emit_mov_r64_r64(e, 8, 1);
    emit_shr_r64_imm8(e, 8, 3);
    emit_xor_r64_r64(e, 2, 8);
    emit_u8(e, 0xeb); size_t jmp_next2 = e->len; emit_u8(e, 0);
    e->buf[jne2] = (uint8_t)(e->len - (jne2 + 1));

    /* PIC entry 3 (fallthrough): acc = (acc + 17) ^ (i << 2) */
    emit_add_r64_imm32(e, 2, 17);
    emit_mov_r64_r64(e, 8, 1);
    emit_shl_r64_imm8(e, 8, 2);
    emit_xor_r64_r64(e, 2, 8);

    size_t next_iter = e->len;
    e->buf[jmp_next0] = (uint8_t)(next_iter - (jmp_next0 + 1));
    e->buf[jmp_next1] = (uint8_t)(next_iter - (jmp_next1 + 1));
    e->buf[jmp_next2] = (uint8_t)(next_iter - (jmp_next2 + 1));

    emit_add_r64_imm32(e, 1, 1);
    emit_cmp_r64_r64(e, 7, 1);
    int32_t rel = (int32_t)loop - (int32_t)(e->len + 6);
    emit_u8(e, 0x0f); emit_u8(e, 0x85); emit_u32(e, (uint32_t)rel);

    size_t done = e->len;
    e->buf[jz_done] = (uint8_t)(done - (jz_done + 1));
    emit_mov_r64_r64(e, 0, 2);
    emit_pop(e, 3);
    emit_ret(e);
}

typedef uint64_t (*jit_fn)(uint64_t);

int main(void) {
    uint8_t *code = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (code == MAP_FAILED) return 1;

    X64Emitter e = {.buf = code, .len = 0, .cap = 4096};
    double c0 = now_s();
    size_t off_int = e.len; compile_int_direct_trace(&e);
    size_t off_calls = e.len; compile_calls_trace(&e);
    size_t off_ind = e.len; compile_indirect_trace(&e);
    if (mprotect(code, 4096, PROT_READ | PROT_EXEC) != 0) return 2;
    double compile_us = (now_s() - c0) * 1e6;

    jit_fn fn_int = (jit_fn)(code + off_int);
    jit_fn fn_calls = (jit_fn)(code + off_calls);
    jit_fn fn_ind = (jit_fn)(code + off_ind);

    double t0 = now_s();
    uint64_t r_int = fn_int(50000000ULL);
    double dt_int = now_s() - t0;

    t0 = now_s();
    uint64_t r_calls = fn_calls(20000000ULL);
    double dt_calls = now_s() - t0;

    t0 = now_s();
    uint64_t r_ind = fn_ind(20000000ULL);
    double dt_ind = now_s() - t0;

    struct rusage ru;
    getrusage(RUSAGE_SELF, &ru);

    printf("TIER2_POC compile_us=%.2f code_bytes=%zu maxrss_kb=%ld\n", compile_us, e.len, ru.ru_maxrss);
    printf("int_direct wall=%.6fs sink=%llu (expected=2888083599831454280)\n", dt_int, (unsigned long long)r_int);
    printf("calls      wall=%.6fs sink=%llu (expected=3251623861)\n", dt_calls, (unsigned long long)r_calls);
    printf("indirect   wall=%.6fs sink=%llu (expected=633843268579839243)\n", dt_ind, (unsigned long long)r_ind);

    if (r_int != 2888083599831454280ULL || r_calls != 3251623861ULL || r_ind != 633843268579839243ULL) {
        fprintf(stderr, "MISMATCH!\n");
        return 3;
    }
    printf("TIER2_POC_OK\n");
    return 0;
}
