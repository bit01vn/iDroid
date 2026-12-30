// SPDX-License-Identifier: GPL-3.0-or-later
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <sys/syscall.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

__attribute__((noinline)) static uint64_t work(unsigned count)
{
    uint64_t result = 0;
    for (unsigned i = 0; i < count; ++i)
        __asm__ volatile("add %0, %0, #1" : "+r"(result));
    return result;
}

static int check_private_remap(void)
{
    uint32_t *code = mmap(NULL, 4096, PROT_READ | PROT_WRITE,
                          MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (code == MAP_FAILED) return 1;
    code[0] = 0x528000a0u; /* mov w0, #5 */
    code[1] = 0xd65f03c0u; /* ret */
    __builtin___clear_cache((char *)code, (char *)code + 8);
    if (mprotect(code, 4096, PROT_READ | PROT_EXEC) || ((int (*)(void))code)() != 5) return 2;
    if (mprotect(code, 4096, PROT_READ | PROT_WRITE)) return 3;
    code[0] = 0x528000e0u; /* mov w0, #7 */
    __builtin___clear_cache((char *)code, (char *)code + 8);
    if (mprotect(code, 4096, PROT_READ | PROT_EXEC) || ((int (*)(void))code)() != 7) return 4;
    void *next = mmap(NULL, 4096, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (next == MAP_FAILED) return 5;
    void *moved = mremap(code, 4096, 4096, MREMAP_MAYMOVE | MREMAP_FIXED, next);
    if (moved == MAP_FAILED || ((int (*)(void))moved)() != 7) return 6;
    return munmap(moved, 4096) != 0;
}

int main(int argc, char **argv)
{
    if (argc != 2) return 1;
    int exercise = !strcmp(argv[1], "range-work");
    uint64_t (*volatile function)(unsigned) = work;
    if (exercise && function(1000) != 1000) return 14;
    if (!strcmp(argv[1], "range") || exercise) {
        if (syscall(SYS_close_range, 3u, 1023u, 0u)) return 2;
    } else if (!strcmp(argv[1], "loop")) {
        for (int fd = 3; fd < 1024; fd++) close(fd);
    } else if (!strcmp(argv[1], "dup")) {
        int fd = open("/dev/null", O_RDONLY);
        if (fd < 0) return 3;
        int source = fcntl(fd, F_DUPFD_CLOEXEC, 1100);
        if (source < 0) return 4;
        for (int dest = 3; dest < 128; dest++) {
            if (dup3(source, dest, O_CLOEXEC) != dest) return 5;
        }
        close(source);
    } else {
        return 6;
    }
    int fds[64];
    for (unsigned i = 0; i < 64; i++) {
        fds[i] = open("/dev/null", O_RDONLY);
        if (fds[i] < 0) return 7;
    }
    if (exercise && function(20000000) != 20000000) return 15;
    if (exercise) {
        for (unsigned i = 0; i < 4096; ++i)
            if (function(i & 255) != (i & 255)) return 16;
        if (check_private_remap()) return 17;
    }
    pid_t child = fork();
    if (child < 0) return 8;
    if (!child) {
        if (!strcmp(argv[1], "dup")) {
            for (int fd = 3; fd < 128; fd++) {
                if (fcntl(fd, F_GETFD) < 0) _exit(12);
            }
        }
        for (unsigned i = 0; i < 64; i++) {
            if (fcntl(fds[i], F_GETFD) < 0) _exit(9);
        }
        _exit(0);
    }
    int status;
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status)) return 10;
    if (!strcmp(argv[1], "dup")) {
        for (int fd = 3; fd < 128; fd++) {
            if (fcntl(fd, F_GETFD) < 0) return 13;
        }
    }
    for (unsigned i = 0; i < 64; i++) {
        if (fcntl(fds[i], F_GETFD) < 0) return 11;
        close(fds[i]);
    }
    puts("FD_LIFECYCLE_OK");
    return 0;
}
