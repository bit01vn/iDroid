// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/mman.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc == 4 && !strcmp(argv[1], "--repeat")) {
        char *end = NULL;
        unsigned long count = strtoul(argv[2], &end, 10);
        if (!end || *end || count < 2 || count > 16384) return 1;
        void *last = NULL;
        for (unsigned long i = 0; i < count; i++) {
            int fd = open(argv[3], O_RDONLY);
            if (fd < 0) return 2;
            last = (void *)(uintptr_t)(0x1000000000ULL + (uint64_t)i * 0x10000);
            void *mapped = mmap(last, 4096, PROT_READ | PROT_EXEC,
                                MAP_PRIVATE | MAP_FIXED, fd, 0);
            if (mapped != last) return 3;
            if (close(fd) != 0) return 4;
        }
        __builtin___clear_cache(last, (char *)last + 8);
        if (((int (*)(void))last)() != 7) return 5;
        printf("FILE_GENERATION_OVERFLOW_OK\n");
        return 0;
    }
    if (argc < 2 || argc > 65) return 1;
    void *mapped[64];
    for (int i = 1; i < argc; i++) {
        int fd = open(argv[i], O_RDONLY);
        if (fd < 0) return 2;
        void *address = (void *)(uintptr_t)(0x1000000000ULL + (uint64_t)(i - 1) * 0x10000);
        mapped[i - 1] = mmap(address, 4096, PROT_READ | PROT_EXEC,
                             MAP_PRIVATE | MAP_FIXED, fd, 0);
        if (mapped[i - 1] != address) return 3;
        if (close(fd) != 0) return 4;

        /* Reuse the just-closed guest descriptor number with another file. The
         * mapping lease must still name the original backing object. */
        int replacement = open("/dev/null", O_RDONLY);
        if (replacement >= 0) close(replacement);
    }
    for (int i = 0; i < argc - 1; i++) {
        __builtin___clear_cache(mapped[i], (char *)mapped[i] + 8);
        if (((int (*)(void))mapped[i])() != 7) return 5;
        munmap(mapped[i], 4096);
    }
    printf("FILE_GENERATION_OK %d\n", argc - 1);
    return 0;
}
