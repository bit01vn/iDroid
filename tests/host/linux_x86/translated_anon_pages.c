/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/mman.h>

int main(int argc, char **argv)
{
    unsigned pages = argc >= 2 ? (unsigned)strtoul(argv[1], NULL, 10) : 4096;
    int file_backed = argc == 3 && !strcmp(argv[2], "file");
    assert(pages >= 1 && pages <= 16384);
    size_t length = (size_t)pages * 4096;
    unsigned char *code = mmap((void *)UINT64_C(0x1000000000), length,
                              PROT_READ | PROT_WRITE,
                              MAP_ANONYMOUS | MAP_PRIVATE | MAP_FIXED_NOREPLACE, -1, 0);
    assert(code != MAP_FAILED);
    int fd = -1;
    if (file_backed) {
        char name[] = "/tmp/idroid-map-epoch-XXXXXX";
        fd = mkstemp(name);
        assert(fd >= 0);
        unlink(name);
        uint32_t data[1024] = {UINT32_C(0x528000e0), UINT32_C(0xd65f03c0)};
        assert(write(fd, data, sizeof data) == sizeof data);
    }
    for (unsigned i = 0; i < pages; ++i) {
        if (file_backed) {
            assert(mmap(code + (size_t)i * 4096, 4096, PROT_READ | PROT_EXEC,
                        MAP_PRIVATE | MAP_FIXED, fd, 0) == code + (size_t)i * 4096);
            continue;
        }
        uint32_t *function = (void *)(code + (size_t)i * 4096);
        function[0] = UINT32_C(0x52800000) | (i << 5); /* mov w0, #i */
        function[1] = UINT32_C(0xd65f03c0);           /* ret */
    }
    if (fd >= 0) close(fd);
    assert(mprotect(code, length, PROT_READ | PROT_EXEC) == 0);
    unsigned result = 0;
    for (unsigned repeat = 0; repeat < 2; ++repeat) {
        for (unsigned i = 0; i < pages; ++i)
            result += ((unsigned (*)(void))(code + (size_t)i * 4096))();
    }
    assert(result == (file_backed ? pages * 14 : pages * (pages - 1)));
    assert(mprotect(code, length, PROT_READ | PROT_WRITE) == 0);
    *(uint32_t *)code = UINT32_C(0x52800160); /* mov w0, #11 */
    assert(mprotect(code, length, PROT_READ | PROT_EXEC) == 0);
    assert(((unsigned (*)(void))code)() == 11);
    assert(munmap(code, length) == 0);
    puts("ANON_PRIVATE_OK");
    return 0;
}
