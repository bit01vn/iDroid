// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <unistd.h>

static int make_file(char *path, unsigned value, uint64_t *id) {
    int fd = mkstemp(path); if (fd < 0 || ftruncate(fd, 4096)) return -1;
    uint32_t code[] = {0x52800000u | (value << 5), 0xd65f03c0u};
    if (pwrite(fd, code, sizeof code, 0) != sizeof code) return -1;
    struct stat st; if (fstat(fd, &st)) return -1;
    *id = ((uint64_t)major(st.st_dev) << 48) ^ ((uint64_t)minor(st.st_dev) << 32) ^ st.st_ino;
    return fd;
}
static int execute(void *address, int expected) {
    fprintf(stderr, "MAP_STAGE pid=%ld expected=%d\n", (long)getpid(), expected);
    __builtin___clear_cache(address, (char *)address + 8);
    return ((int (*)(void))address)() == expected ? 0 : -1;
}
int main(void) {
    char a[] = "/tmp/idroid-map-a-XXXXXX", b[] = "/tmp/idroid-map-b-XXXXXX";
    uint64_t aid, bid; int x = make_file(a, 1, &aid), y = make_file(b, 2, &bid);
    if (x < 0 || y < 0 || aid == bid) return 1;
    void *addr = (void *)(uintptr_t)0x1000000000ULL;
    if (mmap(addr, 4096, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_FIXED, x, 0) != addr || execute(addr, 1)) return 2;
    if (mmap(addr, 4096, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_FIXED, y, 0) != addr || execute(addr, 2)) return 3;
    if (mmap(addr, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0) != addr) return 4;
    uint32_t *code = addr; code[0] = 0x52800060u; code[1] = 0xd65f03c0u;
    if (mprotect(addr, 4096, PROT_READ | PROT_EXEC) || execute(addr, 3)) return 5;
    if (munmap(addr, 4096)) return 6;
    if (mmap(addr, 4096, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_FIXED, x, 0) != addr || execute(addr, 1)) return 7;
    void *other = mmap(NULL, 4096, PROT_READ | PROT_EXEC, MAP_PRIVATE, y, 0);
    if (other == MAP_FAILED || mremap(other, 4096, 4096, MREMAP_MAYMOVE | MREMAP_FIXED, addr) != addr || execute(addr, 2)) return 8;
    pid_t child = fork(); if (child < 0) return 9;
    if (!child) {
        if (mmap(addr, 4096, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_FIXED, x, 0) != addr || execute(addr, 1)) _exit(10);
        _exit(0);
    }
    int status; if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status) || execute(addr, 2)) return 11;
    printf("MAP_IDS %llu %llu\n", (unsigned long long)aid, (unsigned long long)bid);
    munmap(addr, 4096); close(x); close(y); unlink(a); unlink(b); return 0;
}
