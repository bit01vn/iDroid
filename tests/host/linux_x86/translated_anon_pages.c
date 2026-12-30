/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>

int main(int argc, char **argv)
{
    unsigned pages = argc == 2 ? (unsigned)strtoul(argv[1], NULL, 10) : 4096;
    assert(pages >= 1 && pages <= 8192);
    size_t length = (size_t)pages * 4096;
    unsigned char *code = mmap((void *)UINT64_C(0x1000000000), length,
                              PROT_READ | PROT_WRITE,
                              MAP_ANONYMOUS | MAP_PRIVATE | MAP_FIXED_NOREPLACE, -1, 0);
    assert(code != MAP_FAILED);
    for (unsigned i = 0; i < pages; ++i) {
        uint32_t *function = (void *)(code + (size_t)i * 4096);
        function[0] = UINT32_C(0x52800000) | (i << 5); /* mov w0, #i */
        function[1] = UINT32_C(0xd65f03c0);           /* ret */
    }
    assert(mprotect(code, length, PROT_READ | PROT_EXEC) == 0);
    unsigned result = 0;
    for (unsigned repeat = 0; repeat < 2; ++repeat) {
        for (unsigned i = 0; i < pages; ++i)
            result += ((unsigned (*)(void))(code + (size_t)i * 4096))();
    }
    assert(result == pages * (pages - 1));
    assert(mprotect(code, length, PROT_READ | PROT_WRITE) == 0);
    *(uint32_t *)code = UINT32_C(0x528000e0); /* mov w0, #7 */
    assert(mprotect(code, length, PROT_READ | PROT_EXEC) == 0);
    assert(((unsigned (*)(void))code)() == 7);
    assert(munmap(code, length) == 0);
    puts("ANON_PRIVATE_OK");
    return 0;
}
