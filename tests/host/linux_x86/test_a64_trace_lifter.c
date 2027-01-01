/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * Regression & differential tests for AArch64 -> x86_64 Cross-Block Trace Lifter.
 */
#define _GNU_SOURCE
#include "a64_trace_lifter.h"

#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>

typedef void (*trace_fn)(GuestState *);

static uint8_t *alloc_jit(size_t sz) {
    uint8_t *p = mmap(NULL, sz, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    assert(p != MAP_FAILED);
    return p;
}

static void exec_jit(uint8_t *jit, size_t sz, size_t off, GuestState *gs) {
    assert(mprotect(jit, sz, PROT_READ | PROT_EXEC) == 0);
    ((trace_fn)(jit + off))(gs);
    assert(munmap(jit, sz) == 0);
}

static void test_bl_architectural_x30(void) {
    /*
     * 0x1000: BL +8 (0x1008)  -> x30 must become 0x1004
     * 0x1004: RET
     * 0x1008: ADD X0, X0, #1
     * 0x100c: RET
     */
    const uint32_t code[] = {
        0x94000002U, /* bl +8 */
        0xd65f03c0U, /* ret */
        0x91000400U, /* add x0, x0, #1 */
        0xd65f03c0U, /* ret */
    };
    uint8_t *jit = alloc_jit(4096);
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(code, 0x1000, 4, 0x1000, jit, 4096, &len, 32);
    assert(r.status == TRACE_OK);
    assert(r.exit_reason == TRACE_EXIT_RETURN);

    GuestState gs;
    memset(&gs, 0, sizeof(gs));
    gs.x[0] = 41;
    exec_jit(jit, 4096, 0, &gs);
    assert(gs.x[0] == 42);
    assert(gs.x[30] == 0x1004ULL);
}

static void test_shift_variants_and_ror_reject(void) {
    /*
     * ADD X0, X1, X2, LSL #2  (0x8b020820)
     * ADD X3, X1, X2, LSR #1  (0x8b420423)
     * ADD X4, X1, X2, ASR #4  (0x8b821024)
     * EOR X5, X1, X2, ASR #4  (0xca821025)
     * SUB X6, X1, X2, ASR #4  (0xcb821026)
     * RET
     */
    const uint32_t code[] = {
        0x8b020820U,
        0x8b420423U,
        0x8b821024U,
        0xca821025U,
        0xcb821026U,
        0xd65f03c0U,
    };
    uint8_t *jit = alloc_jit(4096);
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(code, 0x2000, 6, 0x2000, jit, 4096, &len, 32);
    assert(r.status == TRACE_OK);

    GuestState gs;
    memset(&gs, 0, sizeof(gs));
    gs.x[1] = 100;
    gs.x[2] = (uint64_t)(-32LL); /* 0xffffffffffffffe0 */
    exec_jit(jit, 4096, 0, &gs);

    uint64_t asr4 = (uint64_t)((int64_t)gs.x[2] >> 4); /* -2 */
    assert(gs.x[0] == 100ULL + (gs.x[2] << 2));
    assert(gs.x[3] == 100ULL + (gs.x[2] >> 1));
    assert(gs.x[4] == 100ULL + asr4);
    assert(gs.x[5] == (100ULL ^ asr4));
    assert(gs.x[6] == 100ULL - asr4);

    /* ROR (shift=3) must be rejected */
    const uint32_t ror_code[] = {
        0x8bc20420U, /* ADD X0, X1, X2, ROR #1 */
        0xd65f03c0U,
    };
    uint8_t buf[256];
    size_t rlen = 0;
    TraceCompileResult rr = lift_a64_trace(ror_code, 0x2000, 2, 0x2000, buf, sizeof(buf), &rlen, 16);
    assert(rr.status == TRACE_ERR_UNSUPPORTED_INSN);
    assert(rlen == 0);
}

static void test_cold_exit_block_and_bounds(void) {
    /*
     * 0x3000: CBZ X0, +12 (0x300c)
     * 0x3004: MOVZ X0, #1
     * 0x3008: RET
     * 0x300c: MOVZ X0, #10   (multi-insn cold exit)
     * 0x3010: ADD X0, X0, #5
     * 0x3014: RET
     */
    const uint32_t code[] = {
        0xb4000060U, /* cbz x0, +12 */
        0xd2800020U, /* movz x0, #1 */
        0xd65f03c0U, /* ret */
        0xd2800140U, /* movz x0, #10 */
        0x91001400U, /* add x0, x0, #5 */
        0xd65f03c0U, /* ret */
    };
    uint8_t *jit = alloc_jit(4096);
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(code, 0x3000, 6, 0x3000, jit, 4096, &len, 32);
    assert(r.status == TRACE_OK);

    GuestState gs;
    memset(&gs, 0, sizeof(gs));
    gs.x[0] = 0;
    exec_jit(jit, 4096, 0, &gs);
    assert(gs.x[0] == 15);

    /* Cold target out of bounds -> TRACE_ERR_OUT_OF_BOUNDS */
    const uint32_t oob_code[] = {
        0xb4000080U, /* cbz x0, +16 (outside 3-insn buffer) */
        0xd2800020U,
        0xd65f03c0U,
    };
    uint8_t buf[256];
    size_t blen = 0;
    TraceCompileResult roob = lift_a64_trace(oob_code, 0x3000, 3, 0x3000, buf, sizeof(buf), &blen, 16);
    assert(roob.status == TRACE_ERR_OUT_OF_BOUNDS);
    assert(blen == 0);
}

static void test_budget_self_loop_and_invalid_inputs(void) {
    /* B . (0x14000000) with max_steps=16 must return TRACE_ERR_BUDGET_EXHAUSTED */
    const uint32_t self_loop[] = {0x14000000U};
    uint8_t buf[512];
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(self_loop, 0x4000, 1, 0x4000, buf, sizeof(buf), &len, 16);
    assert(r.status == TRACE_ERR_BUDGET_EXHAUSTED);
    assert(len == 0);

    /* Invalid args */
    r = lift_a64_trace(NULL, 0x4000, 1, 0x4000, buf, sizeof(buf), &len, 16);
    assert(r.status == TRACE_ERR_INVALID_ARGS);

    /* Invalid entry PC */
    r = lift_a64_trace(self_loop, 0x4000, 1, 0x4002, buf, sizeof(buf), &len, 16);
    assert(r.status == TRACE_ERR_INVALID_ENTRY_PC);
}

static void test_buffer_and_fixup_bounds(void) {
    const uint32_t code[] = {
        0xd2800020U,
        0xd65f03c0U,
    };
    uint8_t tiny[4];
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(code, 0x5000, 2, 0x5000, tiny, sizeof(tiny), &len, 16);
    assert(r.status == TRACE_ERR_OUTPUT_FULL);
    assert(len == 0);

    /* Fixup overflow (>256 CBZ instructions) */
    uint32_t many_cbz[260];
    for (int i = 0; i < 258; ++i) {
        many_cbz[i] = 0xb4000000U; /* cbz x0, +0 */
    }
    many_cbz[258] = 0xd65f03c0U;
    many_cbz[259] = 0xd65f03c0U;
    uint8_t big[16384];
    len = 0;
    r = lift_a64_trace(many_cbz, 0x5000, 260, 0x5000, big, sizeof(big), &len, 300);
    assert(r.status == TRACE_ERR_FIXUP_OVERFLOW);
    assert(len == 0);
}

static void test_indirect_branch_blr_br_and_mem(void) {
    /*
     * 0x6000: STR X0, [X31, #0]   (0xf90003e0)
     * 0x6004: LDR X1, [X31, #0]   (0xf94003e1)
     * 0x6008: SUB X1, X1, #2      (0xd1000821)
     * 0x600c: BLR X2              (0xd63f0040) -> x30=0x6010, pc=x2, side-exit
     */
    const uint32_t code[] = {
        0xf90003e0U,
        0xf94003e1U,
        0xd1000821U,
        0xd63f0040U,
    };
    uint8_t *jit = alloc_jit(4096);
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(code, 0x6000, 4, 0x6000, jit, 4096, &len, 16);
    assert(r.status == TRACE_OK);
    assert(r.exit_reason == TRACE_EXIT_INDIRECT_BRANCH);

    uint64_t gstack[16];
    GuestState gs;
    memset(&gs, 0, sizeof(gs));
    gs.x[0] = 100;
    gs.x[2] = 0xdeadbeefULL;
    gs.x[31] = (uint64_t)(uintptr_t)gstack;
    exec_jit(jit, 4096, 0, &gs);
    assert(gs.x[1] == 98);
    assert(gs.x[30] == 0x6010ULL);
    assert(gs.pc == 0xdeadbeefULL);
    assert(gs.trace_exit == TRACE_EXIT_INDIRECT_BRANCH);

    /* BR X3 */
    const uint32_t br_code[] = {0xd61f0060U};
    jit = alloc_jit(4096);
    len = 0;
    r = lift_a64_trace(br_code, 0x7000, 1, 0x7000, jit, 4096, &len, 16);
    assert(r.status == TRACE_OK);
    assert(r.exit_reason == TRACE_EXIT_INDIRECT_BRANCH);
    memset(&gs, 0, sizeof(gs));
    gs.x[3] = 0xcafebabeULL;
    gs.x[30] = 0x1234ULL;
    exec_jit(jit, 4096, 0, &gs);
    assert(gs.pc == 0xcafebabeULL);
    assert(gs.trace_exit == TRACE_EXIT_INDIRECT_BRANCH);
    assert(gs.x[30] == 0x1234ULL); /* BR does not clobber x30 */
}

static void test_blr_x30_reads_target_before_link_write(void) {
    const uint32_t code[] = {0xd63f03c0U}; /* BLR X30 */
    uint8_t *jit = alloc_jit(4096);
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(code, 0x1000, 1, 0x1000, jit, 4096, &len, 8);
    assert(r.status == TRACE_OK && r.exit_reason == TRACE_EXIT_INDIRECT_BRANCH);
    GuestState gs = {0};
    gs.x[30] = 0x3000;
    exec_jit(jit, 4096, 0, &gs);
    assert(gs.pc == 0x3000);
    assert(gs.x[30] == 0x1004);
    assert(gs.trace_exit == TRACE_EXIT_INDIRECT_BRANCH);
}

static void test_xzr_and_sp_operand_roles(void) {
    /* MOV X0,XZR; ADD X1,SP,#8; ADD SP,SP,#16; CMP XZR,X0; CBZ XZR,+12 */
    const uint32_t code[] = {
        0xaa1f03e0U, 0x910023e1U, 0x910043ffU, 0xeb0003ffU,
        0xb400007fU, 0xd28000a2U, 0xd65f03c0U, 0xd28000c2U, 0xd65f03c0U,
    };
    uint8_t *jit = alloc_jit(4096);
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(code, 0x2000, 9, 0x2000, jit, 4096, &len, 32);
    assert(r.status == TRACE_OK);
    GuestState gs = {0};
    gs.x[31] = 0x4000;
    exec_jit(jit, 4096, 0, &gs);
    assert(gs.x[0] == 0);
    assert(gs.x[1] == 0x4008);
    assert(gs.x[31] == 0x4010);
    assert(gs.x[2] == 6); /* CBZ XZR takes the +12 edge. */
    assert(gs.zf == 1);
}

static void test_runtime_ret_guard(void) {
    /* BL +12; predicted return is 0x3004, but callee replaces LR with x0+4. */
    const uint32_t code[] = {
        0x94000003U, 0xd2800020U, 0xd65f03c0U, /* caller continuation */
        0x9100101eU, 0xd65f03c0U,              /* ADD X30,X0,#4; RET */
    };
    uint8_t *jit = alloc_jit(4096);
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(code, 0x3000, 5, 0x3000, jit, 4096, &len, 16);
    assert(r.status == TRACE_OK && r.exit_reason == TRACE_EXIT_RETURN);
    GuestState gs = {0};
    gs.x[0] = 0x2000;
    exec_jit(jit, 4096, 0, &gs);
    assert(gs.pc == 0x2004);
    assert(gs.x[0] == 0x2000);
    assert(gs.x[30] == 0x2004);
    assert(gs.trace_exit == TRACE_EXIT_RETURN);
}

static void test_xzr_sp_across_supported_data_ops(void) {
    /* ADD/SUB/EOR/MADD/CMP use XZR; STR/LDR use SP as base and XZR as data. */
    const uint32_t code[] = {
        0x8b0103e0U, /* add x0, xzr, x1 */
        0xcb0103e2U, /* sub x2, xzr, x1 */
        0xca0103e3U, /* eor x3, xzr, x1 */
        0x9b017fe4U, /* madd x4, xzr, x1, xzr */
        0xeb1f03ffU, /* cmp xzr, xzr */
        0xf90003ffU, /* str xzr, [sp] */
        0xf94003e5U, /* ldr x5, [sp] */
        0xd65f03c0U,
    };
    uint8_t *jit = alloc_jit(4096);
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(code, 0x4000, 8, 0x4000, jit, 4096, &len, 16);
    assert(r.status == TRACE_OK);
    uint64_t stack[2] = {UINT64_MAX, UINT64_MAX};
    GuestState gs = {0};
    gs.x[1] = 7;
    gs.x[31] = (uint64_t)(uintptr_t)stack;
    exec_jit(jit, 4096, 0, &gs);
    assert(gs.x[0] == 7);
    assert(gs.x[2] == (uint64_t)-7LL);
    assert(gs.x[3] == 7);
    assert(gs.x[4] == 0);
    assert(gs.zf == 1);
    assert(stack[0] == 0 && gs.x[5] == 0);
}

static void test_xzr_discard_and_pair_memory(void) {
    const uint32_t code[] = {
        0xd280003fU, /* movz xzr, #1 */
        0xf280005fU, /* movk xzr, #2 */
        0x8b01001fU, /* add xzr, x0, x1 */
        0xcb01001fU, /* sub xzr, x0, x1 */
        0xca01001fU, /* eor xzr, x0, x1 */
        0xa9bf07ffU, /* stp xzr, x1, [sp, #-16]! */
        0xa8c10fe2U, /* ldp x2, x3, [sp], #16 */
        0xd65f03c0U,
    };
    uint8_t *jit = alloc_jit(4096);
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(code, 0x4800, 8, 0x4800, jit, 4096, &len, 16);
    assert(r.status == TRACE_OK);
    uint64_t stack[4] = {11, 22, 33, 44};
    GuestState gs = {0};
    gs.x[0] = 100;
    gs.x[1] = 7;
    gs.x[31] = (uint64_t)(uintptr_t)(stack + 2);
    exec_jit(jit, 4096, 0, &gs);
    assert(gs.x[31] == (uint64_t)(uintptr_t)(stack + 2));
    assert(gs.x[0] == 100 && gs.x[1] == 7);
    assert(gs.x[2] == 0 && gs.x[3] == 7);
    assert(stack[0] == 0 && stack[1] == 7);
}

static void test_constrained_pair_overlaps_rejected(void) {
    const uint32_t stp_sp[] = {0xa9bf07e0U, 0xd65f03c0U}; /* stp x0,x1,[sp,#-16]! */
    const uint32_t stp_zr_sp[] = {0xa9bf07ffU, 0xd65f03c0U}; /* stp xzr,x1,[sp,#-16]! */
    const uint32_t ldp_same[] = {0xa8c107e0U, 0xd65f03c0U}; /* ldp x0,x1,[sp],#16 expected supported */
    uint8_t buf[512];
    size_t len = 0;
    TraceCompileResult r = lift_a64_trace(stp_sp, 0x5000, 2, 0x5000, buf, sizeof(buf), &len, 8);
    assert(r.status == TRACE_OK);
    len = 0;
    r = lift_a64_trace(stp_zr_sp, 0x5000, 2, 0x5000, buf, sizeof(buf), &len, 8);
    assert(r.status == TRACE_OK);
    len = 0;
    r = lift_a64_trace(ldp_same, 0x5000, 2, 0x5000, buf, sizeof(buf), &len, 8);
    assert(r.status == TRACE_OK);

    const uint32_t stp_overlap[] = {0xa9bf0400U, 0xd65f03c0U}; /* stp x0,x1,[x0,#-16]! */
    len = 0;
    r = lift_a64_trace(stp_overlap, 0x5000, 2, 0x5000, buf, sizeof(buf), &len, 8);
    assert(r.status == TRACE_ERR_UNSUPPORTED_INSN);
    assert(len == 0);

    const uint32_t ldp_overlap[] = {0xa8c10060U, 0xd65f03c0U}; /* ldp x0,x0,[x3],#16 */
    len = 0;
    r = lift_a64_trace(ldp_overlap, 0x5000, 2, 0x5000, buf, sizeof(buf), &len, 8);
    assert(r.status == TRACE_ERR_UNSUPPORTED_INSN);
    assert(len == 0);
}

int main(void) {
    test_bl_architectural_x30();
    test_shift_variants_and_ror_reject();
    test_cold_exit_block_and_bounds();
    test_budget_self_loop_and_invalid_inputs();
    test_buffer_and_fixup_bounds();
    test_indirect_branch_blr_br_and_mem();
    test_blr_x30_reads_target_before_link_write();
    test_xzr_and_sp_operand_roles();
    test_runtime_ret_guard();
    test_xzr_sp_across_supported_data_ops();
    test_constrained_pair_overlaps_rejected();
    test_xzr_discard_and_pair_memory();
    printf("TEST_A64_TRACE_LIFTER_ALL_PASS\n");
    return 0;
}
