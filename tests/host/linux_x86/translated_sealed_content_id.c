// SPDX-License-Identifier: GPL-3.0-or-later
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef MFD_CLOEXEC
#define MFD_CLOEXEC 0x0001U
#endif
#ifndef MFD_ALLOW_SEALING
#define MFD_ALLOW_SEALING 0x0002U
#endif
#ifndef F_ADD_SEALS
#define F_ADD_SEALS 1033
#endif
#ifndef F_SEAL_SEAL
#define F_SEAL_SEAL 0x0001
#endif
#ifndef F_SEAL_SHRINK
#define F_SEAL_SHRINK 0x0002
#endif
#ifndef F_SEAL_GROW
#define F_SEAL_GROW 0x0004
#endif
#ifndef F_SEAL_WRITE
#define F_SEAL_WRITE 0x0008
#endif
#ifndef F_SEAL_FUTURE_WRITE
#define F_SEAL_FUTURE_WRITE 0x0010
#endif

#define TARGET_VA ((void *)0x1000000000ULL)
#define PAGE_SIZE 4096

static int create_code_memfd(uint16_t ret_val, unsigned int mfd_flags, int seals) {
    int fd = (int)syscall(SYS_memfd_create, "idroid-sealed-test", mfd_flags);
    if (fd < 0) {
        perror("memfd_create");
        return -1;
    }
    uint8_t page[PAGE_SIZE];
    memset(page, 0, sizeof(page));
    uint32_t insn0 = 0x52800000U | ((uint32_t)ret_val << 5); /* mov w0, #ret_val */
    uint32_t insn1 = 0xd65f03c0U; /* ret */
    memcpy(page, &insn0, 4);
    memcpy(page + 4, &insn1, 4);

    if (write(fd, page, sizeof(page)) != (ssize_t)sizeof(page)) {
        perror("write");
        close(fd);
        return -1;
    }
    if (seals != 0) {
        if (fcntl(fd, F_ADD_SEALS, seals) != 0) {
            perror("fcntl(F_ADD_SEALS)");
            close(fd);
            return -1;
        }
    }
    return fd;
}

typedef int (*fn_t)(void);

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s <mode> [ret_val]\n", argv[0]);
        return 2;
    }
    const char *mode = argv[1];
    uint16_t ret_val = (argc >= 3) ? (uint16_t)atoi(argv[2]) : 11;

    if (strcmp(mode, "sealed") == 0) {
        int seals = F_SEAL_SEAL | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE;
        int fd = create_code_memfd(ret_val, MFD_CLOEXEC | MFD_ALLOW_SEALING, seals);
        if (fd < 0) return 1;
        void *p = mmap(TARGET_VA, PAGE_SIZE, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_FIXED, fd, 0);
        if (p == MAP_FAILED) { perror("mmap"); return 1; }
        int r = ((fn_t)p)();
        printf("RET=%d\n", r);
        close(fd);
        return 0;
    }
    if (strcmp(mode, "unsealed_0") == 0) {
        int fd = create_code_memfd(ret_val, MFD_CLOEXEC | MFD_ALLOW_SEALING, 0);
        if (fd < 0) return 1;
        void *p = mmap(TARGET_VA, PAGE_SIZE, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_FIXED, fd, 0);
        if (p == MAP_FAILED) { perror("mmap"); return 1; }
        int r = ((fn_t)p)();
        printf("RET=%d\n", r);
        close(fd);
        return 0;
    }
    if (strcmp(mode, "unsealed_seal") == 0) {
        int fd = create_code_memfd(ret_val, MFD_CLOEXEC | MFD_ALLOW_SEALING, F_SEAL_SEAL);
        if (fd < 0) return 1;
        void *p = mmap(TARGET_VA, PAGE_SIZE, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_FIXED, fd, 0);
        if (p == MAP_FAILED) { perror("mmap"); return 1; }
        int r = ((fn_t)p)();
        printf("RET=%d\n", r);
        close(fd);
        return 0;
    }
    if (strcmp(mode, "future_write") == 0) {
        int seals = F_SEAL_SEAL | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_FUTURE_WRITE;
        int fd = create_code_memfd(ret_val, MFD_CLOEXEC | MFD_ALLOW_SEALING, seals);
        if (fd < 0) return 1;
        void *p = mmap(TARGET_VA, PAGE_SIZE, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_FIXED, fd, 0);
        if (p == MAP_FAILED) { perror("mmap"); return 1; }
        int r = ((fn_t)p)();
        printf("RET=%d\n", r);
        close(fd);
        return 0;
    }
    if (strcmp(mode, "cow") == 0) {
        int seals = F_SEAL_SEAL | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE;
        int fd = create_code_memfd(11, MFD_CLOEXEC | MFD_ALLOW_SEALING, seals);
        if (fd < 0) return 1;
        void *p = mmap(TARGET_VA, PAGE_SIZE, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_FIXED, fd, 0);
        if (p == MAP_FAILED) { perror("mmap"); return 1; }
        int r1 = ((fn_t)p)();
        if (mprotect(p, PAGE_SIZE, PROT_READ | PROT_WRITE) != 0) { perror("mprotect rw"); return 1; }
        uint32_t insn0 = 0x52800000U | (42U << 5); /* mov w0, #42 */
        memcpy(p, &insn0, 4);
        if (mprotect(p, PAGE_SIZE, PROT_READ | PROT_EXEC) != 0) { perror("mprotect rx"); return 1; }
        __builtin___clear_cache((char *)p, (char *)p + 8);
        int r2 = ((fn_t)p)();
        printf("COW=%d,%d\n", r1, r2);
        close(fd);
        return 0;
    }
    if (strcmp(mode, "fork_reuse") == 0) {
        int seals = F_SEAL_SEAL | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE;
        int fd1 = create_code_memfd(11, MFD_CLOEXEC | MFD_ALLOW_SEALING, seals);
        if (fd1 < 0) return 1;
        void *p = mmap(TARGET_VA, PAGE_SIZE, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_FIXED, fd1, 0);
        if (p == MAP_FAILED) { perror("mmap"); return 1; }
        pid_t pid = fork();
        if (pid < 0) { perror("fork"); return 1; }
        if (pid == 0) {
            int r1 = ((fn_t)p)();
            int fd2 = create_code_memfd(55, MFD_CLOEXEC | MFD_ALLOW_SEALING, seals);
            if (fd2 < 0) _exit(1);
            if (dup2(fd2, fd1) < 0) _exit(1);
            close(fd2);
            void *p2 = mmap(TARGET_VA, PAGE_SIZE, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_FIXED, fd1, 0);
            if (p2 == MAP_FAILED) _exit(1);
            int r2 = ((fn_t)p2)();
            printf("CHILD=%d,%d\n", r1, r2);
            fflush(stdout);
            _exit(0);
        }
        int status = 0;
        if (waitpid(pid, &status, 0) < 0) { perror("waitpid"); return 1; }
        if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) return 1;
        int r0 = ((fn_t)p)();
        printf("PARENT=%d\n", r0);
        close(fd1);
        return 0;
    }

    fprintf(stderr, "unknown mode: %s\n", mode);
    return 2;
}
