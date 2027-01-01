/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Isolated BLR + PIC dispatch fusion experiment. */
#define main indirect_pic_auto_control_main
#include "indirect_pic_auto.c"
#undef main

static int patch_call_tail(uint8_t *mapping, size_t code_len, uint8_t *dispatcher) {
    if (!mapping || !dispatcher || code_len == 0 || code_len + 11 > JIT_PAGE_SIZE ||
        mprotect(mapping, JIT_PAGE_SIZE, PROT_READ | PROT_WRITE) != 0) return -1;
    size_t at = code_len - 1;
    mapping[at] = 0x48; mapping[at + 1] = 0xb8; /* movabs rax, dispatcher */
    uint64_t address = (uint64_t)(uintptr_t)dispatcher;
    memcpy(mapping + at + 2, &address, sizeof(address));
    mapping[at + 10] = 0xff; mapping[at + 11] = 0xe0; /* jmp rax */
    return mprotect(mapping, JIT_PAGE_SIZE, PROT_READ | PROT_EXEC);
}

static int build_fused_dispatcher(const PicEntry *entries, uint32_t count,
                                  uint64_t return_pc, uint8_t **out, size_t *out_len,
                                  uint64_t *compile_ns) {
    if (count > MAX_PIC_CAPACITY) return -1;
    uint64_t start = now_ns();
    uint8_t *buf = mmap(NULL, JIT_PAGE_SIZE, PROT_READ | PROT_WRITE,
                        MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (buf == MAP_FAILED) return -1;
    size_t len = 0, target_jumps[MAX_PIC_CAPACITY];
    /* Reject malformed BLR state or a mutated LR before dispatching a target. */
    emit_u8(buf, &len, 0x48); emit_u8(buf, &len, 0x83); emit_u8(buf, &len, 0xbf);
    emit_u32(buf, &len, (uint32_t)offsetof(GuestState, trace_exit));
    emit_u8(buf, &len, TRACE_EXIT_INDIRECT_BRANCH);
    emit_u8(buf, &len, 0x75); emit_u8(buf, &len, 0); size_t bad_exit = len - 1;
    emit_u8(buf, &len, 0x48); emit_u8(buf, &len, 0xb8); emit_u64(buf, &len, return_pc);
    emit_u8(buf, &len, 0x48); emit_u8(buf, &len, 0x39); emit_u8(buf, &len, 0x87);
    emit_u32(buf, &len, (uint32_t)offsetof(GuestState, x[30]));
    emit_u8(buf, &len, 0x75); emit_u8(buf, &len, 0); size_t bad_lr = len - 1;
    emit_u8(buf, &len, 0x48); emit_u8(buf, &len, 0x8b); emit_u8(buf, &len, 0x87);
    emit_u32(buf, &len, (uint32_t)offsetof(GuestState, pc));
    for (uint32_t i = 0; i < count; ++i) {
        emit_u8(buf, &len, 0x48); emit_u8(buf, &len, 0xb9); emit_u64(buf, &len, entries[i].target_pc);
        emit_u8(buf, &len, 0x48); emit_u8(buf, &len, 0x39); emit_u8(buf, &len, 0xc8);
        emit_u8(buf, &len, 0x0f); emit_u8(buf, &len, 0x84);
        target_jumps[i] = len; emit_u32(buf, &len, 0);
    }
    /* Misses use the existing bounds-checked ADD/RET decoder. */
    emit_u8(buf, &len, 0x48); emit_u8(buf, &len, 0xb8);
    emit_u64(buf, &len, (uint64_t)(uintptr_t)&guarded_fallback);
    emit_u8(buf, &len, 0xff); emit_u8(buf, &len, 0xe0);
    size_t reject = len; emit_u8(buf, &len, 0xc3);
    buf[bad_exit] = (uint8_t)(reject - bad_exit - 1);
    buf[bad_lr] = (uint8_t)(reject - bad_lr - 1);
    for (uint32_t i = 0; i < count; ++i) {
        size_t target = len;
        emit_u8(buf, &len, 0x48); emit_u8(buf, &len, 0xb8);
        emit_u64(buf, &len, (uint64_t)(uintptr_t)entries[i].fn);
        emit_u8(buf, &len, 0xff); emit_u8(buf, &len, 0xe0);
        int32_t rel = (int32_t)target - (int32_t)(target_jumps[i] + 4);
        memcpy(buf + target_jumps[i], &rel, sizeof(rel));
    }
    if (len > JIT_PAGE_SIZE || mprotect(buf, JIT_PAGE_SIZE, PROT_READ | PROT_EXEC) != 0) {
        munmap(buf, JIT_PAGE_SIZE); return -1;
    }
    *out = buf; *out_len = len; *compile_ns += now_ns() - start;
    return 0;
}

static int run_fused(uint32_t target_count, uint32_t capacity, uint64_t iterations,
                     uint64_t *result_out, double *wall_out, double *dispatch_out,
                     Counters *counters) {
    double total_start = now_s();
    uint32_t call_program[] = {0xd63f0020U}; /* BLR X1 decoded by lift_a64_trace */
    uint32_t target_program[MAX_TARGETS * 2];
    for (uint32_t i = 0; i < MAX_TARGETS; ++i) {
        target_program[i * 2] = 0x91000000U | ((i + 1U) << 10); /* ADD X0,X0,#imm */
        target_program[i * 2 + 1] = 0xd65f03c0U;               /* RET */
    }
    uint8_t *call_map = NULL, *dispatch_map = NULL;
    size_t call_len = 0, dispatch_len = 0;
    TraceFn call_fn = NULL;
    uint64_t compile_start = now_ns();
    if (compile_trace(call_program, CALL_PC, 1, CALL_PC, &call_map, &call_len, &call_fn) != 0) { fprintf(stderr,"call trace compile fail\n"); return -1; }
    counters->compile_ns += now_ns() - compile_start;
    counters->code_bytes += call_len;
    g_fallback_program = target_program; g_fallback_target_count = target_count;
    g_fallback_counters = counters;
    PicEntry entries[MAX_PIC_CAPACITY] = {{0}};
    uint32_t n_entries = 0;
    GuestState gs = {0}; gs.x[0] = 0x123456789abcdef0ULL;
    if (build_fused_dispatcher(entries, 0, CALL_PC + 4, &dispatch_map, &dispatch_len,
                               &counters->compile_ns) != 0) goto fail;
    if (patch_call_tail(call_map, call_len, dispatch_map) != 0) goto fail;
    counters->code_bytes += dispatch_len; counters->guard_code_bytes += dispatch_len;
    counters->peak_resident_code_bytes = call_len + dispatch_len;

    /* Bad target is rejected by the generic decoder without changing its input state. */
    GuestState bad_target = gs;
    bad_target.pc = CALL_PC; bad_target.x[1] = 0xdeadbee0ULL; bad_target.x[30] = 0x77770000ULL;
    invoke_generated_trace(call_fn, &bad_target);
    if (bad_target.trace_exit != TRACE_EXIT_INDIRECT_BRANCH || bad_target.pc != 0xdeadbee0ULL ||
        bad_target.x[30] != CALL_PC + 4 || counters->fallback_calls != 0) goto fail;
    GuestState before_miss = bad_target;
    Counters rejected_call = {0};
    if (fallback_decode_and_run(&bad_target, target_program, target_count, TARGET_BASE, &rejected_call) == 0 ||
        memcmp(&bad_target, &before_miss, sizeof(bad_target)) != 0) goto fail;
    counters->guard_rejects++;

    /* Changed LR makes the generated state guard return without mutation. */
    GuestState bad_lr = gs;
    bad_lr.pc = TARGET_BASE; bad_lr.x[30] = CALL_PC + 8; bad_lr.trace_exit = TRACE_EXIT_INDIRECT_BRANCH;
    GuestState bad_lr_before = bad_lr;
    invoke_generated_trace((TraceFn)(void *)dispatch_map, &bad_lr);
    if (memcmp(&bad_lr, &bad_lr_before, sizeof(bad_lr)) != 0) goto fail;
    counters->guard_rejects++;

    double dispatch_start = now_s();
    for (uint64_t i = 0; i < iterations; ++i) {
        uint32_t id = indirect_pic_target_for(i, target_count);
        uint64_t target_pc = TARGET_BASE + (uint64_t)id * 8;
        gs.pc = CALL_PC; gs.x[1] = target_pc; gs.x[30] = 0; gs.trace_exit = 0;
        uint64_t misses_before = counters->fallback_calls;
        invoke_generated_trace(call_fn, &gs); /* one host crossing for BLR -> dispatch -> target -> RET */
        counters->call_side_exits++; counters->return_side_exits++;
        if (counters->fallback_calls == misses_before) counters->cache_hits++;
        else if (n_entries < capacity) {
            PicEntry *entry = &entries[n_entries];
            uint64_t target_start = now_ns();
            if (compile_trace(target_program, TARGET_BASE, target_count * 2, target_pc,
                              &entry->mapping, &entry->code_len, &entry->fn) != 0) goto fail;
            uint64_t target_ns = now_ns() - target_start;
            counters->compile_ns += target_ns; counters->runtime_compile_ns += target_ns;
            entry->target_pc = target_pc; counters->code_bytes += entry->code_len;
            counters->target_code_bytes += entry->code_len; counters->compiled_targets++; n_entries++;
            uint8_t *next = NULL; size_t next_len = 0; uint64_t rebuild_start = now_ns();
            if (build_fused_dispatcher(entries, n_entries, CALL_PC + 4, &next, &next_len,
                                       &counters->compile_ns) != 0 ||
                patch_call_tail(call_map, call_len, next) != 0) {
                if (next) munmap(next, JIT_PAGE_SIZE);
                goto fail;
            }
            counters->runtime_compile_ns += now_ns() - rebuild_start;
            counters->code_bytes += next_len; counters->guard_code_bytes += next_len;
            uint64_t peak = call_len + counters->target_code_bytes + dispatch_len + next_len;
            if (peak > counters->peak_resident_code_bytes) counters->peak_resident_code_bytes = peak;
            munmap(dispatch_map, JIT_PAGE_SIZE); dispatch_map = next; dispatch_len = next_len;
        }
        if (gs.trace_exit != TRACE_EXIT_RETURN || gs.pc != CALL_PC + 4 || gs.x[30] != CALL_PC + 4) goto fail;
    }
    {
        double end = now_s(); *wall_out = end - total_start;
        *dispatch_out = end - dispatch_start - (double)counters->runtime_compile_ns * 1e-9;
        *result_out = gs.x[0];
    }
    counters->guard_resident_code_bytes = dispatch_len;
    counters->resident_code_bytes = call_len + dispatch_len + counters->target_code_bytes;
    if (counters->resident_code_bytes > counters->peak_resident_code_bytes)
        counters->peak_resident_code_bytes = counters->resident_code_bytes;
    munmap(call_map, JIT_PAGE_SIZE); munmap(dispatch_map, JIT_PAGE_SIZE);
    for (uint32_t i = 0; i < n_entries; ++i) munmap(entries[i].mapping, JIT_PAGE_SIZE);
    return 0;
fail:
    if (call_map) munmap(call_map, JIT_PAGE_SIZE);
    if (dispatch_map) munmap(dispatch_map, JIT_PAGE_SIZE);
    for (uint32_t i = 0; i < n_entries; ++i) if (entries[i].mapping) munmap(entries[i].mapping, JIT_PAGE_SIZE);
    return -1;
}

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    char *end = NULL; unsigned long targets = strtoul(argv[1], &end, 10);
    if (!end || *end || targets < 1 || targets > MAX_TARGETS) return 2;
    unsigned long capacity = strtoul(argv[2], &end, 10);
    if (!end || *end || capacity < 1 || capacity > MAX_PIC_CAPACITY) return 2;
    errno = 0; uint64_t iterations = strtoull(argv[3], &end, 10);
    if (errno || !end || *end || iterations == 0) return 2;
    Counters counters = {0}; uint64_t result = 0; double wall = 0, dispatch = 0;
    if (run_fused((uint32_t)targets, (uint32_t)capacity, iterations,
                  &result, &wall, &dispatch, &counters) != 0) {
        fprintf(stderr, "HARNESS_FAILURE: fused PIC run failed\n"); return 1;
    }
    printf("{\"targets\":%lu,\"capacity\":%lu,\"iterations\":%" PRIu64
           ",\"checksum\":\"%016" PRIx64 "\",\"wall_s\":%.9f,\"dispatch_s\":%.9f"
           ",\"compile_ns\":%" PRIu64 ",\"code_bytes\":%" PRIu64
           ",\"compiled_targets\":%" PRIu64 ",\"target_code_bytes\":%" PRIu64
           ",\"guard_code_bytes_emitted\":%" PRIu64 ",\"guard_resident_code_bytes\":%" PRIu64
           ",\"resident_code_bytes\":%" PRIu64 ",\"peak_resident_code_bytes\":%" PRIu64
           ",\"cache_hits\":%" PRIu64 ",\"cache_misses\":%" PRIu64
           ",\"call_side_exits\":%" PRIu64 ",\"return_side_exits\":%" PRIu64
           ",\"total_side_exits\":%" PRIu64 ",\"host_to_jit_entries\":%" PRIu64
           ",\"fallback_calls\":%" PRIu64 ",\"fallback_instructions\":%" PRIu64
           ",\"guard_rejects\":%" PRIu64 "}\n",
           targets, capacity, iterations, result, wall, dispatch, counters.compile_ns,
           counters.code_bytes, counters.compiled_targets, counters.target_code_bytes,
           counters.guard_code_bytes, counters.guard_resident_code_bytes, counters.resident_code_bytes,
           counters.peak_resident_code_bytes, counters.cache_hits, counters.cache_misses,
           counters.call_side_exits, counters.return_side_exits,
           counters.call_side_exits + counters.return_side_exits, iterations,
           counters.fallback_calls, counters.fallback_instructions, counters.guard_rejects);
    return 0;
}
