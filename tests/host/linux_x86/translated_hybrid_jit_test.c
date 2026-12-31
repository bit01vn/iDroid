/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <setjmp.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

static sigjmp_buf g_segv_jmp;
static volatile sig_atomic_t g_got_segv = 0;

static void segv_handler(int sig)
{
    (void)sig;
    g_got_segv = 1;
    siglongjmp(g_segv_jmp, 1);
}

static uint32_t *map_shared_range_page(uint64_t addr, int prot)
{
    void *p = mmap((void *)addr, 4096, PROT_READ | PROT_WRITE,
                   MAP_ANONYMOUS | MAP_PRIVATE | MAP_FIXED_NOREPLACE, -1, 0);
    if (p == MAP_FAILED) {
        perror("mmap");
        exit(2);
    }
    (void)prot;
    return (uint32_t *)p;
}

static uint32_t *map_file_backed_shared_range_page(uint64_t addr, const uint32_t *code, size_t nwords)
{
    int fd = memfd_create("hybrid-jit-test", MFD_CLOEXEC);
    if (fd < 0) {
        perror("memfd_create");
        exit(2);
    }
    if (ftruncate(fd, 4096) != 0) {
        perror("ftruncate");
        close(fd);
        exit(2);
    }
    size_t nbytes = nwords * sizeof(uint32_t);
    if (write(fd, code, nbytes) != (ssize_t)nbytes) {
        perror("write");
        close(fd);
        exit(2);
    }
    void *p = mmap((void *)addr, 4096, PROT_READ | PROT_EXEC,
                   MAP_PRIVATE | MAP_FIXED_NOREPLACE, fd, 0);
    int saved = errno;
    close(fd);
    if (p == MAP_FAILED) {
        errno = saved;
        perror("mmap(file-backed)");
        exit(2);
    }
    return (uint32_t *)p;
}

static int test_same_pc_different_mapping(void)
{
    const uint64_t addr = UINT64_C(0x180100000);
    pid_t pid = fork();
    assert(pid >= 0);
    if (pid == 0) {
        usleep(50000);
        uint32_t *code = map_shared_range_page(addr, PROT_READ | PROT_EXEC);
        code[0] = UINT32_C(0x52800c60); /* mov w0, #99 */
        code[1] = UINT32_C(0xd65f03c0); /* ret */
        assert(mprotect(code, 4096, PROT_READ | PROT_EXEC) == 0);
        int v = ((int (*)(void))code)();
        if (v != 99) {
            fprintf(stderr, "child got %d expected 99\n", v);
            _exit(3);
        }
        _exit(0);
    }
    uint32_t *code = map_shared_range_page(addr, PROT_READ | PROT_EXEC);
    code[0] = UINT32_C(0x52800540); /* mov w0, #42 */
    code[1] = UINT32_C(0xd65f03c0); /* ret */
    assert(mprotect(code, 4096, PROT_READ | PROT_EXEC) == 0);
    int v = ((int (*)(void))code)();
    assert(v == 42);
    int status = 0;
    assert(waitpid(pid, &status, 0) == pid);
    if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        fprintf(stderr, "same_pc_different_mapping child failed status=%d\n", status);
        return 1;
    }
    puts("SAME_PC_OK");
    return 0;
}

static int test_non_exec_permission(void)
{
    const uint64_t addr = UINT64_C(0x180110000);
    pid_t pid = fork();
    assert(pid >= 0);
    if (pid == 0) {
        usleep(50000);
        uint32_t *code = map_shared_range_page(addr, PROT_READ);
        code[0] = UINT32_C(0x52800540); /* mov w0, #42 */
        code[1] = UINT32_C(0xd65f03c0); /* ret */
        assert(mprotect(code, 4096, PROT_READ) == 0);
        struct sigaction sa;
        memset(&sa, 0, sizeof(sa));
        sa.sa_handler = segv_handler;
        sigaction(SIGSEGV, &sa, NULL);
        if (sigsetjmp(g_segv_jmp, 1) == 0) {
            int v = ((int (*)(void))code)();
            fprintf(stderr, "child executed non-exec page and got %d\n", v);
            _exit(4);
        }
        _exit(g_got_segv ? 0 : 5);
    }
    uint32_t *code = map_shared_range_page(addr, PROT_READ | PROT_EXEC);
    code[0] = UINT32_C(0x52800540); /* mov w0, #42 */
    code[1] = UINT32_C(0xd65f03c0); /* ret */
    assert(mprotect(code, 4096, PROT_READ | PROT_EXEC) == 0);
    assert(((int (*)(void))code)() == 42);
    int status = 0;
    assert(waitpid(pid, &status, 0) == pid);
    if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        fprintf(stderr, "non_exec_permission child failed status=%d\n", status);
        return 1;
    }
    puts("NON_EXEC_OK");
    return 0;
}

static int test_mprotect_invalidation(void)
{
    const uint64_t addr = UINT64_C(0x180120000);
    uint32_t *code = map_shared_range_page(addr, PROT_READ | PROT_EXEC);
    code[0] = UINT32_C(0x52800540); /* mov w0, #42 */
    code[1] = UINT32_C(0xd65f03c0); /* ret */
    assert(mprotect(code, 4096, PROT_READ | PROT_EXEC) == 0);
    assert(((int (*)(void))code)() == 42);

    assert(mprotect(code, 4096, PROT_READ | PROT_WRITE) == 0);
    code[0] = UINT32_C(0x528009a0); /* mov w0, #77 */
    __builtin___clear_cache((char *)code, (char *)(code + 2));
    assert(mprotect(code, 4096, PROT_READ | PROT_EXEC) == 0);
    int v = ((int (*)(void))code)();
    if (v != 77) {
        fprintf(stderr, "mprotect_invalidation got %d expected 77\n", v);
        return 1;
    }
    puts("MPROTECT_OK");
    return 0;
}

static uint32_t *g_loop_code = NULL;

static void *worker_loop(void *arg)
{
    (void)arg;
    uint32_t (*fn)(uint32_t) = (uint32_t (*)(uint32_t))g_loop_code;
    uint32_t acc = 0;
    for (int i = 0; i < 200; ++i) {
        acc += fn(50);
    }
    return (void *)(uintptr_t)acc;
}

static int test_fork_loop_stress(void)
{
    const uint64_t addr = UINT64_C(0x180130000);
    /* uint32_t fn(uint32_t n): sum 1..n in a loop */
    /* w1=0, loop: cbz w0, done; add w1, w1, w0; sub w0, w0, #1; b loop; done: mov w0, w1; ret */
    const uint32_t insns[] = {
        UINT32_C(0x52800001), /* mov w1, #0 */
        UINT32_C(0x34000080), /* cbz w0, +16 (idx 5) */
        UINT32_C(0x0b000021), /* add w1, w1, w0 */
        UINT32_C(0x51000400), /* sub w0, w0, #1 */
        UINT32_C(0x17fffffd), /* b -12 (idx 1) */
        UINT32_C(0x2a0103e0), /* mov w0, w1 */
        UINT32_C(0xd65f03c0), /* ret */
    };
    uint32_t *code = map_file_backed_shared_range_page(
        addr, insns, sizeof(insns) / sizeof(insns[0]));
    g_loop_code = code;

    pid_t pids[4];
    for (int p = 0; p < 4; ++p) {
        pids[p] = fork();
        assert(pids[p] >= 0);
        if (pids[p] == 0) {
            pthread_t t1, t2;
            void *r1 = NULL, *r2 = NULL;
            pthread_create(&t1, NULL, worker_loop, NULL);
            pthread_create(&t2, NULL, worker_loop, NULL);
            pthread_join(t1, &r1);
            pthread_join(t2, &r2);
            if ((uintptr_t)r1 != 200u * 1275u || (uintptr_t)r2 != 200u * 1275u) {
                _exit(6);
            }
            _exit(0);
        }
    }
    for (int p = 0; p < 4; ++p) {
        int status = 0;
        assert(waitpid(pids[p], &status, 0) == pids[p]);
        if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) {
            fprintf(stderr, "fork_loop_stress child %d failed status=%d\n", p, status);
            return 1;
        }
    }
    puts("FORK_STRESS_OK");
    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 2) {
        return 2;
    }
    if (!strcmp(argv[1], "same_pc")) return test_same_pc_different_mapping();
    if (!strcmp(argv[1], "non_exec")) return test_non_exec_permission();
    if (!strcmp(argv[1], "mprotect")) return test_mprotect_invalidation();
    if (!strcmp(argv[1], "fork_stress")) return test_fork_loop_stress();
    return 2;
}
