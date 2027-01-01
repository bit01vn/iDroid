/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * F1.4 & F1.5 Differential Lifter Host: runs synthetic ARM64 cases through
 * a64_trace_lifter (with generic trace-cache + side-exit dispatch for BLR/BR)
 * and dumps architectural X0..X28, SP delta, and stack FNV-1a hash.
 */
#define _GNU_SOURCE
#include "a64_trace_lifter.h"
#include "diff_corpus.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

typedef void (*trace_fn)(GuestState *);

typedef struct {
    uint64_t entry_pc;
    size_t jit_off;
    TraceCompileResult res;
} TraceCacheEntry;

static uint64_t fnv1a_hash(const uint8_t *p, size_t n) {
    uint64_t h = 14695981039346656037ULL;
    for (size_t i = 0; i < n; ++i) {
        h ^= p[i];
        h *= 1099511628211ULL;
    }
    return h;
}

int main(void) {
    size_t n_cases = sizeof(kDiffCases) / sizeof(kDiffCases[0]);
    uint8_t *gstack = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (gstack == MAP_FAILED) return 1;
    uint8_t *jit = mmap(NULL, 65536, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (jit == MAP_FAILED) return 1;

    uint64_t stack_top = (uint64_t)(uintptr_t)(gstack + 4096 - 128);
    const uint64_t sentinel_ret = 0x99990000ULL;

    for (size_t i = 0; i < n_cases; ++i) {
        const DiffCase *tc = &kDiffCases[i];
        memset(gstack, 0xA5, 4096);

        GuestState gs;
        memset(&gs, 0, sizeof(gs));
        for (int r = 0; r < 30; ++r) gs.x[r] = tc->init_x[r];
        gs.x[30] = sentinel_ret;
        gs.x[31] = stack_top;
        gs.pc = tc->entry_pc;
        gs.trace_exit = 0;

        TraceCacheEntry cache[32];
        size_t n_cache = 0;
        size_t jit_used = 0;
        int rejected = 0;
        int dispatch_steps = 0;
        int runtime_exits = 0;

        while (gs.pc != sentinel_ret && dispatch_steps < 1000) {
            dispatch_steps++;
            TraceCacheEntry *hit = NULL;
            for (size_t c = 0; c < n_cache; ++c) {
                if (cache[c].entry_pc == gs.pc) { hit = &cache[c]; break; }
            }
            if (!hit) {
                if (n_cache >= 32) { rejected = 2; break; }
                if (mprotect(jit, 65536, PROT_READ | PROT_WRITE) != 0) return 2;
                size_t len = 0;
                TraceCompileResult res = lift_a64_trace(
                    tc->code, tc->base_pc, tc->n_insns, gs.pc,
                    jit + jit_used, 65536 - jit_used, &len, 256);
                if (res.status != TRACE_OK) {
                    rejected = 1;
                    break;
                }
                cache[n_cache] = (TraceCacheEntry){.entry_pc = gs.pc, .jit_off = jit_used, .res = res};
                hit = &cache[n_cache++];
                jit_used += len;
                if (mprotect(jit, 65536, PROT_READ | PROT_EXEC) != 0) return 3;
            }
            /* Execute trace; for top-level RET (when trace doesn't overwrite gs.pc), assume return to x[30] */
            uint64_t prev_pc = gs.pc;
            ((trace_fn)(jit + hit->jit_off))(&gs);
            if (gs.trace_exit != 0) {
                /* Runtime side exit (for example, an inlined RET whose LR changed). */
                runtime_exits++;
            } else if (hit->res.exit_reason == TRACE_EXIT_RETURN && gs.pc == prev_pc) {
                gs.pc = gs.x[30];
            } else if (hit->res.exit_reason == TRACE_EXIT_INDIRECT_BRANCH) {
                /* BLR/BR wrote target to gs.pc */
            }
        }

        if (rejected == 1) {
            printf("CASE %s UNSUPPORTED_AND_REJECTED\n", tc->name);
            continue;
        }
        if (rejected != 0 || dispatch_steps >= 1000) {
            printf("CASE %s HARNESS_FAILURE reason=%s steps=%d\n", tc->name,
                   rejected == 2 ? "cache_capacity" : "dispatch_limit", dispatch_steps);
            continue;
        }

        int64_t sp_delta = (int64_t)(gs.x[31] - stack_top);
        for (size_t off = 0; off + sizeof(uint64_t) <= 4096; off += sizeof(uint64_t)) {
            uint64_t word;
            memcpy(&word, gstack + off, sizeof(word));
            if (word >= (uint64_t)(uintptr_t)gstack &&
                word < (uint64_t)(uintptr_t)(gstack + 4096)) {
                word = 0x8887ff80ULL + (word - (uint64_t)(uintptr_t)gstack);
                memcpy(gstack + off, &word, sizeof(word));
            }
        }
        uint64_t sh = fnv1a_hash(gstack, 4096);
        printf("CASE %s pc=%016llx sp_delta=%lld zf=%016llx stack_hash=%016llx",
               tc->name, (unsigned long long)gs.pc, (long long)sp_delta,
               (unsigned long long)gs.zf, (unsigned long long)sh);
        for (int r = 0; r < 29; ++r) {
            uint64_t v = gs.x[r];
            if (v >= (uint64_t)(uintptr_t)gstack &&
                v < (uint64_t)(uintptr_t)(gstack + 4096)) {
                v = 0x8887ff80ULL + (v - (uint64_t)(uintptr_t)gstack);
            }
            printf(" x%d=%016llx", r, (unsigned long long)v);
        }
        uint64_t x29 = gs.x[29];
        if (x29 >= (uint64_t)(uintptr_t)gstack &&
            x29 < (uint64_t)(uintptr_t)(gstack + 4096)) {
            x29 = 0x8887ff80ULL + (x29 - (uint64_t)(uintptr_t)gstack);
        }
        printf(" x29=%016llx x30=%016llx runtime_exit=%llu runtime_exits=%d\n",
               (unsigned long long)x29, (unsigned long long)gs.x[30],
               (unsigned long long)gs.trace_exit, runtime_exits);
    }
    return 0;
}
