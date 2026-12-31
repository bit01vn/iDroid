/* SPDX-License-Identifier: GPL-3.0-or-later */
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <signal.h>
#include <pthread.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <ucontext.h>
#include <unistd.h>

#ifndef PROT_BTI
#define PROT_BTI 0x10
#endif

/* Linux AArch64 signal ABI supplies PC and PSTATE.BTYPE in ucontext_t.
 * All executable fixture bytes below are our own NOP/RET test sequence. */
static _Atomic unsigned trap_count;
static _Thread_local volatile uintptr_t expected_trap_pc;
static void *expected_nx_address;
static void *toggle_page;
static size_t page_size;
static _Atomic int toggle_done;

static void sigill_handler(int sig, siginfo_t *info, void *opaque)
{
    ucontext_t *uc = opaque;
    if (sig != SIGILL || (uintptr_t)info->si_addr != expected_trap_pc ||
        uc->uc_mcontext.pc != expected_trap_pc) {
        _exit(20);
    }
    uc->uc_mcontext.pc += 4;
    /* Resume beyond the fault without carrying the consumed branch type. */
    uc->uc_mcontext.pstate &= ~(3UL << 10);
    atomic_fetch_add_explicit(&trap_count, 1, memory_order_relaxed);
}

static void sigsegv_exit(int sig, siginfo_t *info, void *opaque)
{
    (void)sig;
    (void)info;
    (void)opaque;
    _exit(sig == SIGSEGV && info->si_addr == expected_nx_address &&
          info->si_code == SEGV_ACCERR ? 0 : 21);
}

static void emit_nop_ret(void *p)
{
    uint32_t *insn = p;
    insn[0] = 0xd503201f; /* nop */
    insn[1] = 0xd65f03c0; /* ret */
    __builtin___clear_cache(p, (char *)p + 8);
}

static void call_page(void *p)
{
    expected_trap_pc = (uintptr_t)p;
    ((void (*)(void))p)();
    expected_trap_pc = 0;
}

static int expect_calls(void *p, unsigned calls, unsigned expected_traps,
                        const char *label)
{
    unsigned before = atomic_load_explicit(&trap_count, memory_order_relaxed);
    for (unsigned i = 0; i < calls; i++) {
        call_page(p);
    }
    unsigned after = atomic_load_explicit(&trap_count, memory_order_relaxed);
    if (after - before != expected_traps) {
        fprintf(stderr, "%s: expected %u traps, got %u\n", label,
                expected_traps, after - before);
        return 1;
    }
    return 0;
}

static void *toggle_bti(void *unused)
{
    (void)unused;
    for (unsigned i = 0; i < 500; i++) {
        int prot = PROT_READ | PROT_EXEC | ((i & 1) ? PROT_BTI : 0);
        if (mprotect(toggle_page, page_size, prot) != 0) {
            perror("thread mprotect");
            atomic_store_explicit(&toggle_done, -1, memory_order_relaxed);
            return NULL;
        }
    }
    atomic_store_explicit(&toggle_done, 1, memory_order_relaxed);
    return NULL;
}

int main(void)
{
    struct sigaction sa = {0};
    page_size = (size_t)getpagesize();
    sa.sa_sigaction = sigill_handler;
    sa.sa_flags = SA_SIGINFO;
    if (sigaction(SIGILL, &sa, NULL) != 0) {
        perror("sigaction SIGILL");
        return 1;
    }

    char *base = mmap(NULL, page_size * 3, PROT_READ | PROT_WRITE,
                      MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (base == MAP_FAILED) {
        perror("mmap initial");
        return 1;
    }
    emit_nop_ret(base);
    emit_nop_ret(base + page_size);
    emit_nop_ret(base + 2 * page_size);
    if (mprotect(base, page_size * 3,
                 PROT_READ | PROT_EXEC | PROT_BTI) != 0) {
        perror("mprotect add BTI");
        return 1;
    }

    fprintf(stderr, "stage=initial BTI\n");
    if (expect_calls(base, 2, 2, "warm first guarded interval") ||
        expect_calls(base + 2 * page_size, 1, 1, "reuse guarded interval")) {
        return 1;
    }
    fprintf(stderr, "stage=split\n");
    if (mprotect(base + page_size, page_size, PROT_READ | PROT_EXEC) != 0) {
        perror("mprotect split and clear BTI");
        return 1;
    }
    if (expect_calls(base + page_size, 1, 0, "cleared middle page") ||
        expect_calls(base, 1, 1, "left guarded page after split") ||
        expect_calls(base + 2 * page_size, 1, 1, "right guarded page after split")) {
        return 1;
    }

    fprintf(stderr, "stage=map fixed\n");
    if (munmap(base + 2 * page_size, page_size) != 0) {
        perror("munmap guarded page");
        return 1;
    }
    void *fixed = mmap(base + 2 * page_size, page_size,
                       PROT_READ | PROT_WRITE,
                       MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
    if (fixed != base + 2 * page_size) {
        perror("MAP_FIXED replacement");
        return 1;
    }
    emit_nop_ret(fixed);
    if (mprotect(fixed, page_size, PROT_READ | PROT_EXEC) != 0 ||
        expect_calls(fixed, 1, 0, "MAP_FIXED replacement without BTI")) {
        perror("mprotect MAP_FIXED replacement");
        return 1;
    }

    fprintf(stderr, "stage=fork\n");
    if (mprotect(base, page_size, PROT_READ | PROT_EXEC | PROT_BTI) != 0 ||
        expect_calls(base, 1, 1, "warm parent BTI before fork")) {
        perror("mprotect BTI before fork");
        return 1;
    }
    pid_t child = fork();
    if (child < 0) {
        perror("fork");
        return 1;
    }
    if (child == 0) {
        atomic_store_explicit(&trap_count, 0, memory_order_relaxed);
        if (mprotect(base, page_size, PROT_READ | PROT_EXEC) != 0) {
            _exit(10);
        }
        call_page(base);
        _exit(atomic_load_explicit(&trap_count, memory_order_relaxed) == 0 ? 0 : 11);
    }
    int status = 0;
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        fprintf(stderr, "fork child stale-cache check failed: status=%d\n", status);
        return 1;
    }
    if (expect_calls(base, 1, 1, "parent BTI state after child mutation")) {
        return 1;
    }

    fprintf(stderr, "stage=nx\n");
    pid_t nx_child = fork();
    if (nx_child < 0) {
        perror("fork NX");
        return 1;
    }
    if (nx_child == 0) {
        struct sigaction sx = {0};
        sx.sa_sigaction = sigsegv_exit;
        sx.sa_flags = SA_SIGINFO;
        sigaction(SIGSEGV, &sx, NULL);
        if (mprotect(fixed, page_size, PROT_READ) != 0) {
            _exit(12);
        }
        expected_nx_address = fixed;
        call_page(fixed);
        _exit(13); /* Returning means NX was not enforced. */
    }
    if (waitpid(nx_child, &status, 0) != nx_child || !WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        fprintf(stderr, "NX permission check failed: status=%d\n", status);
        return 1;
    }

    fprintf(stderr, "stage=thread\n");
    toggle_page = base;
    atomic_store_explicit(&trap_count, 0, memory_order_relaxed);
    pthread_t thread;
    if (pthread_create(&thread, NULL, toggle_bti, NULL) != 0) {
        perror("pthread_create");
        return 1;
    }
    for (unsigned i = 0; i < 5000; i++) {
        call_page(toggle_page);
    }
    pthread_join(thread, NULL);
    if (atomic_load_explicit(&toggle_done, memory_order_relaxed) != 1) {
        fprintf(stderr, "concurrent mprotect toggler failed\n");
        return 1;
    }
    if (mprotect(base, page_size, PROT_READ | PROT_EXEC) != 0 ||
        expect_calls(base, 1, 0, "final cleared BTI after thread stress") ||
        mprotect(base, page_size, PROT_READ | PROT_EXEC | PROT_BTI) != 0 ||
        expect_calls(base, 1, 1, "final restored BTI after thread stress")) {
        fprintf(stderr, "final post-stress permission state mismatch\n");
        return 1;
    }

    puts("pageflags-cache stress: PASS");
    return 0;
}
