// SPDX-License-Identifier: GPL-3.0-or-later
// Execute fresh file-backed code in forked descendants without host exec.
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

static int fresh_code(unsigned value) {
    char path[] = "/tmp/idroid-child-code-XXXXXX";
    int fd = mkstemp(path);
    if (fd < 0) return 1;
    uint32_t code[1024] = { 0x52800000u | (value << 5), 0xd65f03c0u };
    if (write(fd, code, sizeof code) != sizeof code) return 2;
    void *mapping = mmap(NULL, sizeof code, PROT_READ | PROT_EXEC, MAP_PRIVATE, fd, 0);
    if (mapping == MAP_FAILED) return 3;
    int result = ((int (*)(void))mapping)();
    munmap(mapping, sizeof code);
    close(fd);
    unlink(path);
    return result != (int)value;
}

int main(void) {
    dprintf(1, "PARENT %ld\n", (long)getpid());
    if (fresh_code(11)) return 1;
    pid_t child = fork();
    if (child < 0) return 2;
    if (!child) {
        dprintf(1, "CHILD %ld\n", (long)getpid());
        if (fresh_code(22)) _exit(3);
        pid_t nested = fork();
        if (nested < 0) _exit(4);
        if (!nested) {
            dprintf(1, "GRANDCHILD %ld\n", (long)getpid());
            _exit(fresh_code(33) ? 5 : 0);
        }
        int status;
        if (waitpid(nested, &status, 0) != nested || !WIFEXITED(status) || WEXITSTATUS(status)) _exit(6);
        _exit(fresh_code(44) ? 7 : 0);
    }
    int status;
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status)) return 8;
    if (fresh_code(55)) return 9;
    puts("CHILD_RECONNECT_OK");
    return 0;
}
