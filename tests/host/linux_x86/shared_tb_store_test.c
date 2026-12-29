// SPDX-License-Identifier: GPL-3.0-or-later
#define _GNU_SOURCE
#include "tools/linux_x86/shared_tb/store.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc == 2) {
        static SharedTbStore child; off_t pos; int hit;
        if (shared_tb_open(&child, argv[1]) ||
            shared_tb_intern(&child, "key", 3, "code", 4, &pos, &hit)) return 2;
        shared_tb_close(&child);
        return !(hit && pos == 4096);
    }
    char directory[] = "/tmp/idroid-tb-test-XXXXXX", path[256];
    assert(mkdtemp(directory));
    snprintf(path, sizeof path, "%s/pool", directory);
    static SharedTbStore s;
    assert(shared_tb_open(&s, path) == 0);
    for (int i = 0; i < 8; ++i) {
        pid_t p = fork(); assert(p >= 0);
        if (!p) {
            off_t offset; int reused;
            if (shared_tb_intern(&s, "key", 3, "code", 4, &offset, &reused)) _exit(1);
            _exit(offset == 4096 ? 0 : 2);
        }
    }
    for (int i = 0; i < 8; ++i) { int status; assert(wait(&status) > 0); assert(WIFEXITED(status) && WEXITSTATUS(status) == 0); }
    off_t offset; int reused;
    assert(shared_tb_intern(&s, "key", 3, "code", 4, &offset, &reused) == 0 && reused && offset == 4096);
    char found[16]; size_t found_size;
    assert(shared_tb_find(&s, "key", 3, found, sizeof found, &found_size, &offset) == 0 &&
           found_size == 4 && !memcmp(found, "code", 4) && offset == 4096);
    assert(shared_tb_find(&s, "absent", 6, found, sizeof found, &found_size, &offset) == -1 && errno == ENOENT);
    pid_t independent = fork(); assert(independent >= 0);
    if (!independent) { execl("/proc/self/exe", argv[0], path, (char *)NULL); _exit(3); }
    int independent_status; assert(waitpid(independent, &independent_status, 0) == independent);
    assert(WIFEXITED(independent_status) && WEXITSTATUS(independent_status) == 0);
    assert(shared_tb_intern(&s, "other", 5, "code", 4, &offset, &reused) == 0 && !reused && offset == 12288);
    unsigned char *p = shared_tb_map(&s, offset);
    assert(p != MAP_FAILED && !memcmp(p, "code", 4));
    assert(munmap(p, 4096) == 0);
    assert(shared_tb_map(&s, 20480) == MAP_FAILED);
    assert(shared_tb_intern(&s, "x", 1, "x", 4097, &offset, &reused) == -1);
    assert(shared_tb_intern(&s, "key", 3, "different", 9, &offset, &reused) == 0 && !reused);
    for (unsigned i = 0; i < 4093; ++i) {
        char key[32];
        int size = snprintf(key, sizeof key, "key-%u", i);
        assert(size > 0);
        assert(shared_tb_intern(&s, key, (size_t)size, "code", 4, &offset, &reused) == 0 && !reused);
    }
    assert(shared_tb_intern(&s, "key", 3, "code", 4, &offset, &reused) == 0 && reused && offset == 4096);
    assert(shared_tb_find(&s, "key-4092", 8, found, sizeof found, &found_size, &offset) == 0 &&
           found_size == 4 && !memcmp(found, "code", 4));
    shared_tb_close(&s);
    int fd = open(path, O_WRONLY | O_TRUNC); assert(fd >= 0);
    assert(write(fd, "bad", 3) == 3); close(fd);
    assert(shared_tb_open(&s, path) == -1);
    assert(unlink(path) == 0);
    assert(shared_tb_open_packed(&s, path) == 0);
    for (unsigned i = 0; i < 4; i++) {
        char key[2] = {(char)('a' + i), 0};
        assert(shared_tb_intern(&s, key, 1, "body", 4, &offset, &reused) == 0 && !reused);
        assert(offset == 4096 + (off_t)i * 2048);
        const void *payload;
        void *page = shared_tb_map_packed(&s, offset, 1, &payload);
        assert(page != MAP_FAILED && !memcmp(payload, "body", 4));
        assert(munmap(page, 4096) == 0);
    }
    /* Verify packed store capacity beyond 4096 records and fast hit lookups. */
    for (unsigned i = 0; i < 5000; i++) {
        char key[32];
        int size = snprintf(key, sizeof key, "pkey-%u", i);
        assert(size > 0);
        assert(shared_tb_intern(&s, key, (size_t)size, "body", 4, &offset, &reused) == 0 && !reused);
    }
    for (unsigned i = 0; i < 5000; i += 250) {
        char key[32];
        int size = snprintf(key, sizeof key, "pkey-%u", i);
        assert(size > 0);
        assert(shared_tb_find(&s, key, (size_t)size, found, sizeof found, &found_size, &offset) == 0 &&
               found_size == 4 && !memcmp(found, "body", 4));
    }
    assert(shared_tb_find(&s, "pkey-4999", 9, found, sizeof found, &found_size, &offset) == 0 &&
           found_size == 4 && !memcmp(found, "body", 4));
    assert(shared_tb_find(&s, "pkey-missing", 12, found, sizeof found, &found_size, &offset) == -1 &&
           errno == ENOENT);
    shared_tb_close(&s);
    assert(unlink(path) == 0); assert(rmdir(directory) == 0);
    puts("shared_tb_store: ok");
}
