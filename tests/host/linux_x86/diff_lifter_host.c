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

        TraceCacheEntry cache[32];
        size_t n_cache = 0;
        size_t jit_used = 0;
        int rejected = 0;
        int dispatch_steps = 0;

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
            if (hit->res.exit_reason == TRACE_EXIT_RETURN && gs.pc == prev_pc) {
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
            printf("CASE %s INVALID_TRACE\n", tc->name);
            continue;
        }

        int64_t sp_delta = (int64_t)(gs.x[31] - stack_top);
        uint64_t sh = fnv1a_hash(gstack, 4096);
        printf("CASE %s sp_delta=%lld stack_hash=%016llx",
               tc->name, (long long)sp_delta, (unsigned long long)sh);
        for (int r = 0; r < 29; ++r) {
            printf(" x%d=%016llx", r, (unsigned long long)gs.x[r]);
        }
        printf("\n");
    }
    return 0;
}
