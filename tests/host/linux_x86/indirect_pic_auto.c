/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _GNU_SOURCE
#include "a64_trace_lifter.h"
#include "indirect_pic_workload.h"

#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>

enum {
    CALL_PC = 0x10000,
    TARGET_BASE = 0x20000,
    MAX_TARGETS = 16,
    MAX_PIC_CAPACITY = 6,
    JIT_PAGE_SIZE = 4096,
};

typedef void (*TraceFn)(GuestState *);

typedef struct {
    uint64_t target_pc;
    uint8_t *mapping;
    size_t code_len;
    TraceFn fn;
} PicEntry;

typedef struct {
    uint64_t compile_ns;
    uint64_t code_bytes;
    uint64_t target_code_bytes;
    uint64_t guard_code_bytes;
    uint64_t guard_resident_code_bytes;
    uint64_t resident_code_bytes;
    uint64_t peak_resident_code_bytes;
    uint64_t compiled_targets;
    uint64_t cache_hits;
    uint64_t cache_misses;
    uint64_t call_side_exits;
    uint64_t return_side_exits;
    uint64_t runtime_compile_ns;
    uint64_t fallback_calls;
    uint64_t fallback_instructions;
    uint64_t guard_rejects;
} Counters;

static const uint32_t *g_fallback_program;
static uint32_t g_fallback_target_count;
static Counters *g_fallback_counters;

static void emit_u8(uint8_t *buf, size_t *len, uint8_t value) { buf[(*len)++] = value; }
static void emit_u32(uint8_t *buf, size_t *len, uint32_t value) {
    for (int i = 0; i < 4; ++i) emit_u8(buf, len, (uint8_t)(value >> (i * 8)));
}
static void emit_u64(uint8_t *buf, size_t *len, uint64_t value) {
    for (int i = 0; i < 8; ++i) emit_u8(buf, len, (uint8_t)(value >> (i * 8)));
}

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

#if defined(__clang__)
__attribute__((no_sanitize("function")))
#endif
static void invoke_generated_trace(TraceFn fn, GuestState *gs) {
    fn(gs);
}

static int compile_trace(const uint32_t *insns, uint64_t base_pc, size_t n_insns,
                         uint64_t entry_pc, uint8_t **mapping_out,
                         size_t *code_len_out, TraceFn *fn_out) {
    uint8_t *mapping = mmap(NULL, JIT_PAGE_SIZE, PROT_READ | PROT_WRITE,
                            MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mapping == MAP_FAILED) return -1;
    size_t code_len = 0;
    TraceCompileResult result = lift_a64_trace(insns, base_pc, n_insns, entry_pc,
                                               mapping, JIT_PAGE_SIZE, &code_len, 64);
    if (result.status != TRACE_OK || code_len == 0 ||
        mprotect(mapping, JIT_PAGE_SIZE, PROT_READ | PROT_EXEC) != 0) {
        munmap(mapping, JIT_PAGE_SIZE);
        return -1;
    }
    *mapping_out = mapping;
    *code_len_out = code_len;
    *fn_out = (TraceFn)(void *)mapping;
    return 0;
}

static int fallback_decode_and_run(GuestState *gs, const uint32_t *program,
                                   uint32_t target_count, uint64_t target_base,
                                   Counters *counters) {
    uint64_t pc = gs->pc;
    if (pc < target_base) return -1;
    uint64_t delta = pc - target_base;
    if ((delta & 7ULL) != 0 || delta / 8ULL >= target_count) return -1;
    size_t offset = (size_t)(delta / 4ULL);
    uint32_t insn = program[offset];
    uint32_t ret = program[offset + 1];
    if ((insn & 0xffc003ffU) != 0x91000000U || ret != 0xd65f03c0U) return -1;
    uint64_t imm = (insn >> 10) & 0xfffU;
    gs->x[0] += imm;
    gs->pc = gs->x[30];
    gs->trace_exit = TRACE_EXIT_RETURN;
    counters->fallback_calls++;
    counters->fallback_instructions += 2;
    counters->cache_misses++;
    return 0;
}

static void guarded_fallback(GuestState *gs) {
    if (fallback_decode_and_run(gs, g_fallback_program, g_fallback_target_count,
                                TARGET_BASE, g_fallback_counters) != 0) {
        /* fallback_decode_and_run validates before any architectural write. */
    }
}

static int build_guard_dispatcher(const PicEntry *entries, uint32_t n_entries,
                                  uint8_t **mapping_out, size_t *code_len_out,
                                  uint64_t *compile_ns_out) {
    if (n_entries > MAX_PIC_CAPACITY) return -1;
    uint64_t start = now_ns();
    uint8_t *mapping = mmap(NULL, JIT_PAGE_SIZE, PROT_READ | PROT_WRITE,
                            MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (mapping == MAP_FAILED) return -1;
    size_t len = 0;
    size_t patch_offsets[MAX_PIC_CAPACITY];

    /* mov rax, [rdi + offsetof(GuestState, pc)] */
    emit_u8(mapping, &len, 0x48); emit_u8(mapping, &len, 0x8b); emit_u8(mapping, &len, 0x87);
    emit_u32(mapping, &len, (uint32_t)offsetof(GuestState, pc));
    for (uint32_t i = 0; i < n_entries; ++i) {
        /* mov rcx, target_pc; cmp rax, rcx; je target block */
        emit_u8(mapping, &len, 0x48); emit_u8(mapping, &len, 0xb9);
        emit_u64(mapping, &len, entries[i].target_pc);
        emit_u8(mapping, &len, 0x48); emit_u8(mapping, &len, 0x39); emit_u8(mapping, &len, 0xc8);
        emit_u8(mapping, &len, 0x0f); emit_u8(mapping, &len, 0x84);
        patch_offsets[i] = len;
        emit_u32(mapping, &len, 0);
    }

    /* Miss path calls the generic, bounds-checked decoder. */
    emit_u8(mapping, &len, 0x48); emit_u8(mapping, &len, 0xb8);
    emit_u64(mapping, &len, (uint64_t)(uintptr_t)&guarded_fallback);
    emit_u8(mapping, &len, 0xff); emit_u8(mapping, &len, 0xe0); /* jmp rax: preserve SysV entry alignment */

    for (uint32_t i = 0; i < n_entries; ++i) {
        size_t target = len;
        emit_u8(mapping, &len, 0x48); emit_u8(mapping, &len, 0xb8);
        emit_u64(mapping, &len, (uint64_t)(uintptr_t)entries[i].fn);
        emit_u8(mapping, &len, 0xff); emit_u8(mapping, &len, 0xe0); /* jmp rax: target returns to caller */
        int32_t rel = (int32_t)target - (int32_t)(patch_offsets[i] + 4);
        memcpy(mapping + patch_offsets[i], &rel, sizeof(rel));
    }
    if (len > JIT_PAGE_SIZE || mprotect(mapping, JIT_PAGE_SIZE, PROT_READ | PROT_EXEC) != 0) {
        munmap(mapping, JIT_PAGE_SIZE);
        return -1;
    }
    *mapping_out = mapping;
    *code_len_out = len;
    *compile_ns_out += now_ns() - start;
    return 0;
}

static int run(uint32_t target_count, uint32_t capacity, uint64_t iterations,
               uint64_t *result_out, double *wall_out, double *dispatch_out,
               Counters *counters) {
    double total_start = now_s();
    uint32_t call_program[] = {0xd63f0020U}; /* blr x1 */
    uint32_t target_program[MAX_TARGETS * 2];
    for (uint32_t i = 0; i < MAX_TARGETS; ++i) {
        target_program[i * 2] = 0x91000000U | ((i + 1U) << 10); /* add x0, x0, #(i+1) */
        target_program[i * 2 + 1] = 0xd65f03c0U;               /* ret */
    }

    uint8_t *call_mapping = NULL;
    size_t call_len = 0;
    TraceFn call_fn = NULL;
    uint64_t compile_start = now_ns();
    if (compile_trace(call_program, CALL_PC, 1, CALL_PC,
                      &call_mapping, &call_len, &call_fn) != 0) return -1;
    counters->compile_ns += now_ns() - compile_start;
    counters->code_bytes += call_len;
    g_fallback_program = target_program;
    g_fallback_target_count = target_count;
    g_fallback_counters = counters;

    PicEntry entries[MAX_PIC_CAPACITY] = {{0}};
    uint32_t n_entries = 0;
    GuestState gs;
    memset(&gs, 0, sizeof(gs));
    gs.x[0] = 0x123456789abcdef0ULL;

    uint8_t *dispatcher_mapping = NULL;
    size_t dispatcher_len = 0;
    if (build_guard_dispatcher(entries, 0, &dispatcher_mapping,
                               &dispatcher_len, &counters->compile_ns) != 0) {
        munmap(call_mapping, JIT_PAGE_SIZE);
        return -1;
    }
    counters->code_bytes += dispatcher_len;
    counters->guard_code_bytes += dispatcher_len;
    counters->peak_resident_code_bytes = call_len + dispatcher_len;

    /* Exercise the emitted guard miss and prove the generic decoder rejects without mutation. */
    GuestState invalid = gs;
    invalid.pc = 0xdeadbee0ULL;
    invalid.x[30] = 0x77770000ULL;
    invalid.trace_exit = TRACE_EXIT_COLD_BRANCH;
    GuestState invalid_before = invalid;
    uint64_t fallback_before_guard = counters->fallback_calls;
    invoke_generated_trace((TraceFn)(void *)dispatcher_mapping, &invalid);
    if (counters->fallback_calls != fallback_before_guard ||
        memcmp(&invalid, &invalid_before, sizeof(invalid)) != 0) {
        munmap(call_mapping, JIT_PAGE_SIZE);
        munmap(dispatcher_mapping, JIT_PAGE_SIZE);
        return -1;
    }
    counters->guard_rejects++;

    double dispatch_start = now_s();
    for (uint64_t i = 0; i < iterations; ++i) {
        uint32_t id = indirect_pic_target_for(i, target_count);
        uint64_t target_pc = TARGET_BASE + (uint64_t)id * 8ULL;
        gs.pc = CALL_PC;
        gs.x[1] = target_pc;
        gs.trace_exit = 0;
        invoke_generated_trace(call_fn, &gs);
        counters->call_side_exits++;
        if (gs.trace_exit != TRACE_EXIT_INDIRECT_BRANCH || gs.pc != target_pc ||
            gs.x[30] != CALL_PC + 4ULL) {
            munmap(call_mapping, JIT_PAGE_SIZE);
            for (uint32_t j = 0; j < n_entries; ++j) munmap(entries[j].mapping, JIT_PAGE_SIZE);
            return -1;
        }

        uint64_t fallback_before = counters->fallback_calls;
        gs.trace_exit = 0;
        invoke_generated_trace((TraceFn)(void *)dispatcher_mapping, &gs);
        if (counters->fallback_calls == fallback_before) {
            counters->cache_hits++;
        } else if (n_entries < capacity) {
            uint64_t target_compile_start = now_ns();
            PicEntry *entry = &entries[n_entries];
            if (compile_trace(target_program, TARGET_BASE, target_count * 2,
                              target_pc, &entry->mapping, &entry->code_len, &entry->fn) != 0) {
                munmap(call_mapping, JIT_PAGE_SIZE);
                munmap(dispatcher_mapping, JIT_PAGE_SIZE);
                for (uint32_t j = 0; j < n_entries; ++j) munmap(entries[j].mapping, JIT_PAGE_SIZE);
                return -1;
            }
            uint64_t target_compile_ns = now_ns() - target_compile_start;
            counters->compile_ns += target_compile_ns;
            counters->runtime_compile_ns += target_compile_ns;
            entry->target_pc = target_pc;
            counters->code_bytes += entry->code_len;
            counters->target_code_bytes += entry->code_len;
            counters->compiled_targets++;
            uint64_t resident_before_dispatcher_replace = call_len + dispatcher_len + counters->target_code_bytes;
            if (resident_before_dispatcher_replace > counters->peak_resident_code_bytes) {
                counters->peak_resident_code_bytes = resident_before_dispatcher_replace;
            }
            n_entries++;
            uint8_t *new_dispatcher = NULL;
            size_t new_dispatcher_len = 0;
            uint64_t dispatcher_compile_start = now_ns();
            if (build_guard_dispatcher(entries, n_entries, &new_dispatcher,
                                       &new_dispatcher_len, &counters->compile_ns) != 0) {
                munmap(call_mapping, JIT_PAGE_SIZE);
                munmap(dispatcher_mapping, JIT_PAGE_SIZE);
                for (uint32_t j = 0; j < n_entries; ++j) munmap(entries[j].mapping, JIT_PAGE_SIZE);
                return -1;
            }
            counters->runtime_compile_ns += now_ns() - dispatcher_compile_start;
            counters->code_bytes += new_dispatcher_len;
            counters->guard_code_bytes += new_dispatcher_len;
            uint64_t peak_during_guard_rebuild = call_len + counters->target_code_bytes +
                                                  dispatcher_len + new_dispatcher_len;
            if (peak_during_guard_rebuild > counters->peak_resident_code_bytes) {
                counters->peak_resident_code_bytes = peak_during_guard_rebuild;
            }
            munmap(dispatcher_mapping, JIT_PAGE_SIZE);
            dispatcher_mapping = new_dispatcher;
            dispatcher_len = new_dispatcher_len;
        }
        if (gs.trace_exit != TRACE_EXIT_RETURN || gs.pc != CALL_PC + 4ULL) {
            munmap(call_mapping, JIT_PAGE_SIZE);
            munmap(dispatcher_mapping, JIT_PAGE_SIZE);
            for (uint32_t j = 0; j < n_entries; ++j) munmap(entries[j].mapping, JIT_PAGE_SIZE);
            return -1;
        }
        counters->return_side_exits++;
    }
    double dispatch_end = now_s();
    *wall_out = dispatch_end - total_start;
    *dispatch_out = (dispatch_end - dispatch_start) - (double)counters->runtime_compile_ns * 1e-9;
    *result_out = gs.x[0];
    uint64_t resident_code_bytes = call_len + dispatcher_len + counters->target_code_bytes;
    counters->guard_resident_code_bytes = dispatcher_len;
    counters->resident_code_bytes = resident_code_bytes;
    if (resident_code_bytes > counters->peak_resident_code_bytes) {
        counters->peak_resident_code_bytes = resident_code_bytes;
    }
    munmap(call_mapping, JIT_PAGE_SIZE);
    munmap(dispatcher_mapping, JIT_PAGE_SIZE);
    for (uint32_t j = 0; j < n_entries; ++j) munmap(entries[j].mapping, JIT_PAGE_SIZE);
    return 0;
}

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    char *end = NULL;
    unsigned long target_count = strtoul(argv[1], &end, 10);
    if (!end || *end || target_count < 1 || target_count > MAX_TARGETS) return 2;
    unsigned long capacity = strtoul(argv[2], &end, 10);
    if (!end || *end || capacity < 1 || capacity > MAX_PIC_CAPACITY) return 2;
    errno = 0;
    uint64_t iterations = strtoull(argv[3], &end, 10);
    if (errno || !end || *end || iterations == 0) return 2;
    Counters counters = {0};
    uint64_t result = 0;
    double wall = 0, dispatch = 0;
    if (run((uint32_t)target_count, (uint32_t)capacity, iterations,
            &result, &wall, &dispatch, &counters) != 0) {
        fprintf(stderr, "HARNESS_FAILURE: guarded PIC run failed\n");
        return 1;
    }
    printf("{\"targets\":%lu,\"capacity\":%lu,\"iterations\":%" PRIu64
           ",\"checksum\":\"%016" PRIx64 "\",\"wall_s\":%.9f,\"dispatch_s\":%.9f"
           ",\"compile_ns\":%" PRIu64 ",\"code_bytes\":%" PRIu64
           ",\"compiled_targets\":%" PRIu64 ",\"target_code_bytes\":%" PRIu64
           ",\"guard_code_bytes_emitted\":%" PRIu64 ",\"guard_resident_code_bytes\":%" PRIu64
           ",\"resident_code_bytes\":%" PRIu64 ",\"peak_resident_code_bytes\":%" PRIu64
           ",\"cache_hits\":%" PRIu64 ",\"cache_misses\":%" PRIu64
           ",\"call_side_exits\":%" PRIu64 ",\"return_side_exits\":%" PRIu64
           ",\"total_side_exits\":%" PRIu64
           ",\"fallback_calls\":%" PRIu64 ",\"fallback_instructions\":%" PRIu64
           ",\"guard_rejects\":%" PRIu64 "}\n",
           target_count, capacity, iterations, result, wall, dispatch,
           counters.compile_ns, counters.code_bytes, counters.compiled_targets,
           counters.target_code_bytes, counters.guard_code_bytes, counters.guard_resident_code_bytes,
           counters.resident_code_bytes,
           counters.peak_resident_code_bytes, counters.cache_hits, counters.cache_misses,
           counters.call_side_exits, counters.return_side_exits,
           counters.call_side_exits + counters.return_side_exits,
           counters.fallback_calls, counters.fallback_instructions, counters.guard_rejects);
    return 0;
}
