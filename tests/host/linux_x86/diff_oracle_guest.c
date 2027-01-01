/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * F1.5 Differential Oracle Guest: runs synthetic ARM64 cases under QEMU Y
 * and dumps architectural X0..X30, SP, and stack FNV-1a hash.
 */
#define _GNU_SOURCE
#include "diff_corpus.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

typedef struct {
    uint64_t x[31];
    uint64_t sp;
} OracleRegs;

static uint64_t fnv1a_hash(const uint8_t *p, size_t n) {
    uint64_t h = 14695981039346656037ULL;
    for (size_t i = 0; i < n; ++i) {
        h ^= p[i];
        h *= 1099511628211ULL;
    }
    return h;
}

/*
 * AArch64 assembly trampoline:
 * void run_guest_trampoline(OracleRegs *regs, void *entry);
 * Saves host callee-saved regs + SP + LR on host stack, loads guest X0..X30 & SP,
 * sets guest LR (X30) to return_here, jumps to entry, then saves guest X0..X30 & SP.
 */
extern void run_guest_trampoline(OracleRegs *regs, void *entry);

__asm__(
    ".text\n"
    ".align 2\n"
    ".global run_guest_trampoline\n"
    ".type run_guest_trampoline, %function\n"
    "run_guest_trampoline:\n"
        /* Save host frame & callee-saved regs (12 regs = 96 bytes + x0=regs = 112 bytes) */
        "stp x29, x30, [sp, #-112]!\n"
        "stp x19, x20, [sp, #16]\n"
        "stp x21, x22, [sp, #32]\n"
        "stp x23, x24, [sp, #48]\n"
        "stp x25, x26, [sp, #64]\n"
        "stp x27, x28, [sp, #80]\n"
        "str x0,       [sp, #96]\n"  /* save OracleRegs* on host stack */
        "mov x19, sp\n"              /* save host SP in x19 temporarily? No, use TP or host stack? */
        /* Wait: guest modifies SP! Save host SP in a static global via x9. */
        "adrp x9, g_host_sp\n"
        "add  x9, x9, :lo12:g_host_sp\n"
        "mov  x10, sp\n"
        "str  x10, [x9]\n"

        /* Load guest SP from regs->sp (offset 248) */
        "ldr x10, [x0, #248]\n"
        "mov sp, x10\n"

        /* Load guest X2..X29 from regs (x0, x1 loaded last) */
        "ldp x2,  x3,  [x0, #16]\n"
        "ldp x4,  x5,  [x0, #32]\n"
        "ldp x6,  x7,  [x0, #48]\n"
        "ldp x8,  x9,  [x0, #64]\n"
        "ldp x10, x11, [x0, #80]\n"
        "ldp x12, x13, [x0, #96]\n"
        "ldp x14, x15, [x0, #112]\n"
        "ldp x16, x17, [x0, #128]\n"
        "ldp x18, x19, [x0, #144]\n"
        "ldp x20, x21, [x0, #160]\n"
        "ldp x22, x23, [x0, #176]\n"
        "ldp x24, x25, [x0, #192]\n"
        "ldp x26, x27, [x0, #208]\n"
        "ldp x28, x29, [x0, #224]\n"

        /* Set guest X30 (LR) = 1f, save entry in x16? Wait: x16 is caller-clobbered, use x17=entry */
        "mov x17, x1\n"
        "adr x30, 1f\n"
        "ldp x0, x1, [x0, #0]\n"
        "mov x16, #1\n"
        "cmp xzr, x16\n"            /* deterministic initial Z=0, matching GuestState */
        "br x17\n"

        "1:\n"
        "adr  x16, 1b\n"
        "adrp x17, g_return_pc\n"
        "add  x17, x17, :lo12:g_return_pc\n"
        "str  x16, [x17]\n"
        "mrs  x16, nzcv\n"
        "adrp x17, g_ret_nzcv\n"
        "add  x17, x17, :lo12:g_ret_nzcv\n"
        "str  x16, [x17]\n"
        /* Temporarily stash guest x16, x17 in globals or swap sp back after saving sp? */
        "adrp x16, g_ret_x16\n"
        "add  x16, x16, :lo12:g_ret_x16\n"
        "str  x0, [x16, #0]\n"
        "mov  x0, sp\n"
        "str  x0, [x16, #8]\n"       /* g_ret_sp = guest SP */

        /* Restore host SP */
        "adrp x0, g_host_sp\n"
        "add  x0, x0, :lo12:g_host_sp\n"
        "ldr  x0, [x0]\n"
        "mov  sp, x0\n"

        /* Load OracleRegs* into x0 */
        "ldr x0, [sp, #96]\n"
        "str x1, [x0, #8]\n"
        "stp x2,  x3,  [x0, #16]\n"
        "stp x4,  x5,  [x0, #32]\n"
        "stp x6,  x7,  [x0, #48]\n"
        "stp x8,  x9,  [x0, #64]\n"
        "stp x10, x11, [x0, #80]\n"
        "stp x12, x13, [x0, #96]\n"
        "stp x14, x15, [x0, #112]\n"
        "stp x16, x17, [x0, #128]\n"
        "stp x18, x19, [x0, #144]\n"
        "stp x20, x21, [x0, #160]\n"
        "stp x22, x23, [x0, #176]\n"
        "stp x24, x25, [x0, #192]\n"
        "stp x26, x27, [x0, #208]\n"
        "stp x28, x29, [x0, #224]\n"
        "str x30,      [x0, #240]\n"
        /* Store saved guest x0 and guest SP */
        "adrp x16, g_ret_x16\n"
        "add  x16, x16, :lo12:g_ret_x16\n"
        "ldr  x1, [x16, #0]\n"
        "str  x1, [x0, #0]\n"
        "ldr  x1, [x16, #8]\n"
        "str  x1, [x0, #248]\n"

        /* Restore host callee-saved regs */
        "ldp x19, x20, [sp, #16]\n"
        "ldp x21, x22, [sp, #32]\n"
        "ldp x23, x24, [sp, #48]\n"
        "ldp x25, x26, [sp, #64]\n"
        "ldp x27, x28, [sp, #80]\n"
        "ldp x29, x30, [sp], #112\n"
        "ret\n"
);

uint64_t g_host_sp = 0;
uint64_t g_ret_x16[2] = {0, 0};
uint64_t g_return_pc = 0;
uint64_t g_ret_nzcv = 0;

int main(void) {
    size_t n_cases = sizeof(kDiffCases) / sizeof(kDiffCases[0]);
    uint8_t *code_mem = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (code_mem == MAP_FAILED) return 1;
    uint8_t *gstack = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (gstack == MAP_FAILED) return 1;

    uint64_t real_base = (uint64_t)(uintptr_t)code_mem;
    uint64_t stack_top = (uint64_t)(uintptr_t)(gstack + 4096 - 128);

    for (size_t i = 0; i < n_cases; ++i) {
        const DiffCase *tc = &kDiffCases[i];
        if (tc->expect_unsupported) {
            printf("CASE %s UNSUPPORTED_SKIP\n", tc->name);
            continue;
        }
        if (mprotect(code_mem, 4096, PROT_READ | PROT_WRITE) != 0) return 2;
        memcpy(code_mem, tc->code, tc->n_insns * sizeof(uint32_t));
        if (mprotect(code_mem, 4096, PROT_READ | PROT_EXEC) != 0) return 3;
        __builtin___clear_cache((char *)code_mem, (char *)(code_mem + tc->n_insns * 4));

        memset(gstack, 0xA5, 4096);
        OracleRegs regs;
        memset(&regs, 0, sizeof(regs));
        for (int r = 0; r < 31; ++r) {
            uint64_t v = tc->init_x[r];
            if (v >= tc->base_pc && v < tc->base_pc + (uint64_t)tc->n_insns * 4ULL) {
                v = real_base + (v - tc->base_pc);
            }
            regs.x[r] = v;
        }
        regs.sp = stack_top;

        void *entry = (void *)(uintptr_t)(real_base + (tc->entry_pc - tc->base_pc));
        run_guest_trampoline(&regs, entry);

        /* Normalize SP delta and any code-pointer values relative to base */
        int64_t sp_delta = (int64_t)(regs.sp - stack_top);
        for (size_t off = 0; off + sizeof(uint64_t) <= 4096; off += sizeof(uint64_t)) {
            uint64_t word;
            memcpy(&word, gstack + off, sizeof(word));
            if (word == g_return_pc) {
                word = 0x99990000ULL;
            } else if (word >= real_base && word < real_base + tc->n_insns * 4ULL) {
                word = tc->base_pc + (word - real_base);
            } else if (word >= (uint64_t)(uintptr_t)gstack &&
                       word < (uint64_t)(uintptr_t)(gstack + 4096)) {
                word = 0x8887ff80ULL + (word - (uint64_t)(uintptr_t)gstack);
            }
            memcpy(gstack + off, &word, sizeof(word));
        }
        uint64_t sh = fnv1a_hash(gstack, 4096);
        uint64_t x30 = regs.x[30] == g_return_pc ? 0x99990000ULL : regs.x[30];

        printf("CASE %s pc=%016llx sp_delta=%lld zf=%016llx stack_hash=%016llx",
               tc->name, (unsigned long long)0x99990000ULL, (long long)sp_delta,
               (unsigned long long)((g_ret_nzcv >> 30) & 1), (unsigned long long)sh);
        for (int r = 0; r < 29; ++r) {
            uint64_t v = regs.x[r];
            if (v == g_return_pc) {
                v = 0x99990000ULL;
            } else if (v >= real_base && v < real_base + (uint64_t)tc->n_insns * 4ULL) {
                v = tc->base_pc + (v - real_base);
            } else if (v >= (uint64_t)(uintptr_t)gstack &&
                       v < (uint64_t)(uintptr_t)(gstack + 4096)) {
                v = 0x8887ff80ULL + (v - (uint64_t)(uintptr_t)gstack);
            }
            printf(" x%d=%016llx", r, (unsigned long long)v);
        }
        uint64_t x29 = regs.x[29];
        if (x29 == g_return_pc) {
            x29 = 0x99990000ULL;
        } else if (x29 >= real_base && x29 < real_base + tc->n_insns * 4ULL) {
            x29 = tc->base_pc + (x29 - real_base);
        } else if (x29 >= (uint64_t)(uintptr_t)gstack &&
                   x29 < (uint64_t)(uintptr_t)(gstack + 4096)) {
            x29 = 0x8887ff80ULL + (x29 - (uint64_t)(uintptr_t)gstack);
        }
        printf(" x29=%016llx x30=%016llx runtime_exit=0 runtime_exits=0\n",
               (unsigned long long)x29, (unsigned long long)x30);
        fflush(stdout);
    }
    return 0;
}
