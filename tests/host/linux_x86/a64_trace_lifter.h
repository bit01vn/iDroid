/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * AArch64 -> x86_64 Cross-Block Trace Lifter public interface.
 */
#ifndef A64_TRACE_LIFTER_H
#define A64_TRACE_LIFTER_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint64_t x[32]; /* x0..x30, x31 = sp */
    uint64_t pc;
    uint64_t zf;    /* simplified Z flag for CMP + B.NE / CBZ */
    uint64_t trace_exit; /* actual terminal exit reason; generated entry resets it */
} GuestState;

typedef enum {
    TRACE_EXIT_NONE = 0,
    TRACE_EXIT_RETURN = 1,
    TRACE_EXIT_INDIRECT_BRANCH = 2,
    TRACE_EXIT_COLD_BRANCH = 3,
} TraceExitReason;

typedef enum {
    TRACE_OK = 0,
    TRACE_ERR_INVALID_ARGS = -1,
    TRACE_ERR_INVALID_ENTRY_PC = -2,
    TRACE_ERR_EMPTY_TRACE = -3,
    TRACE_ERR_OUT_OF_BOUNDS = -4,
    TRACE_ERR_UNSUPPORTED_INSN = -5,
    TRACE_ERR_BUDGET_EXHAUSTED = -6,
    TRACE_ERR_CALL_STACK_OVERFLOW = -7,
    TRACE_ERR_OUTPUT_FULL = -8,
    TRACE_ERR_FIXUP_OVERFLOW = -9,
    TRACE_ERR_LABEL_OVERFLOW = -10,
} TraceCompileStatus;

typedef struct {
    TraceCompileStatus status;
    TraceExitReason exit_reason;
    size_t code_len;
    size_t steps_lifted;
    uint64_t fail_pc;
    uint32_t fail_insn;
} TraceCompileResult;

/*
 * Lift an AArch64 trace starting at entry_pc into x86_64 machine code
 * operating on GuestState* passed in rdi.
 *
 * On TRACE_OK, *out_len_inout is updated to the new buffer length and
 * result.code_len holds the number of bytes emitted for this trace.
 * On error, *out_len_inout is left unchanged.
 * Terminal RET/BR/BLR publish GuestState.pc and trace_exit. An inlined RET
 * validates its predicted target; mismatches publish the actual target and exit.
 * Compile-time exit_reason does not identify which runtime exit was taken.
 */
TraceCompileResult lift_a64_trace(
    const uint32_t *insns,
    uint64_t base_pc,
    size_t n_insns,
    uint64_t entry_pc,
    uint8_t *out_buf,
    size_t out_cap,
    size_t *out_len_inout,
    int max_steps
);

#ifdef __cplusplus
}
#endif

#endif /* A64_TRACE_LIFTER_H */
