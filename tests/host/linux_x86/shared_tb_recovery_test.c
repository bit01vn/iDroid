// SPDX-License-Identifier: GPL-3.0-or-later
#define _GNU_SOURCE
#include "tools/linux_x86/shared_tb/store.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static int crash_after_body;
static int fail_next_write;
static SharedTbStore store;
ssize_t __real_pwrite(int fd, const void *buf, size_t count, off_t offset);
ssize_t __wrap_pwrite(int fd, const void *buf, size_t count, off_t offset) {
    if (fail_next_write) {
        fail_next_write = 0;
        errno = EIO;
        return -1;
    }
    ssize_t result = __real_pwrite(fd, buf, count, offset);
    if (crash_after_body && result > 0) _exit(77);
    return result;
}

static void make_path(char dir[64], char path[96]) {
    strcpy(dir, "/tmp/idroid-tb-recover-XXXXXX");
    assert(mkdtemp(dir));
    snprintf(path, 96, "%s/pool", dir);
}

static off_t add(SharedTbStore *s, const char *key, const char *value) {
    off_t offset; int reused;
    assert(shared_tb_intern(s, key, strlen(key), value, strlen(value), &offset, &reused) == 0);
    assert(!reused);
    return offset;
}

static void assert_found(SharedTbStore *s, const char *key, const char *value) {
    char output[64]; size_t length; off_t offset;
    assert(shared_tb_find(s, key, strlen(key), output, sizeof output, &length, &offset) == 0);
    assert(length == strlen(value) && !memcmp(output, value, length));
}

static void test_killed_writer_recovery(void) {
    char dir[64], path[96]; make_path(dir, path);
    assert(shared_tb_open_packed(&store, path) == 0);
    assert(add(&store, "stable", "prefix") == 4096);
    shared_tb_close(&store);
    pid_t child = fork(); assert(child >= 0);
    if (!child) {
        static SharedTbStore writer;
        if (shared_tb_open_packed(&writer, path) != 0) _exit(2);
        crash_after_body = 1;
        (void)add(&writer, "interrupted", "body");
        _exit(3);
    }
    int status;
    assert(waitpid(child, &status, 0) == child && WIFEXITED(status) && WEXITSTATUS(status) == 77);
    struct stat before, after;
    assert(stat(path, &before) == 0 && before.st_size == 4096 + 2 * 2048);
    assert(shared_tb_open_packed_recover(&store, path, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == 0);
    assert(stat(path, &after) == 0 && after.st_size == 4096 + 2048);
    assert_found(&store, "stable", "prefix");
    char output[16]; size_t length; off_t offset;
    errno = 0;
    assert(shared_tb_find(&store, "interrupted", 11, output, sizeof output, &length, &offset) == -1 && errno == ENOENT);
    assert(add(&store, "after", "recovered") == 4096 + 2048);
    shared_tb_close(&store);
    assert(shared_tb_open_packed_recover(&store, path, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == 0);
    assert_found(&store, "after", "recovered");
    shared_tb_close(&store);
    assert(unlink(path) == 0 && rmdir(dir) == 0);
}

static void test_partial_tail_trims_but_committed_corruption_refuses(void) {
    char dir[64], path[96]; make_path(dir, path);
    assert(shared_tb_open_packed(&store, path) == 0);
    off_t first = add(&store, "one", "1");
    off_t middle = add(&store, "two", "2");
    off_t last = add(&store, "three", "3");
    shared_tb_close(&store);
    int fd = open(path, O_RDWR | O_CLOEXEC); assert(fd >= 0);
    const unsigned char partial[] = {0, 0, 0, 0, 0, 0, 0};
    assert(pwrite(fd, partial, sizeof partial, 4096 + 3 * 2048) == sizeof partial);
    struct stat st; assert(fstat(fd, &st) == 0);
    assert(shared_tb_open_packed_recover(&store, path, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == 0);
    assert(stat(path, &st) == 0 && st.st_size == 4096 + 3 * 2048);
    shared_tb_close(&store);

    uint32_t zero = 0;
    assert(pwrite(fd, &zero, sizeof zero, middle) == sizeof zero);
    assert(pwrite(fd, partial, sizeof partial, 4096 + 3 * 2048) == sizeof partial);
    assert(fstat(fd, &st) == 0);
    errno = 0;
    assert(shared_tb_open_packed_recover(&store, path, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == -1 && errno == EINVAL);
    struct stat unchanged; assert(fstat(fd, &unchanged) == 0 && unchanged.st_size == st.st_size);
    uint32_t one = 1;
    assert(pwrite(fd, &one, sizeof one, middle) == sizeof one);
    assert(ftruncate(fd, 4096 + 3 * 2048) == 0);
    uint32_t invalid_length = 4097;
    assert(pwrite(fd, &invalid_length, sizeof invalid_length, last) == sizeof invalid_length);
    assert(fstat(fd, &st) == 0);
    errno = 0;
    assert(shared_tb_open_packed_recover(&store, path, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == -1 && errno == EINVAL);
    assert(fstat(fd, &unchanged) == 0 && unchanged.st_size == st.st_size);
    close(fd);
    assert(unlink(path) == 0 && rmdir(dir) == 0);
    (void)first;
}

static void test_write_error_rolls_back(void) {
    char dir[64], path[96]; make_path(dir, path);
    assert(shared_tb_open_packed(&store, path) == 0);
    add(&store, "prefix", "ok");
    struct stat before, after; assert(fstat(store.fd, &before) == 0);
    off_t offset; int reused;
    fail_next_write = 1;
    assert(shared_tb_intern(&store, "failed", 6, "payload", 7, &offset, &reused) == -1 && errno == EIO);
    assert(fstat(store.fd, &after) == 0 && after.st_size == before.st_size);
    assert(add(&store, "next", "ok") == before.st_size);
    shared_tb_close(&store);
    assert(unlink(path) == 0 && rmdir(dir) == 0);
}

static void test_size_marker_prevents_ambiguous_recovery(void) {
    char dir[64], path[96]; make_path(dir, path);
    assert(shared_tb_open_packed_sized(&store, path, SHARED_TB_LARGE_PACKED_RECORD_SIZE) == 0);
    assert(add(&store, "large", "committed-payload") == 4096);
    shared_tb_close(&store);
    struct stat before, after;
    assert(stat(path, &before) == 0);
    errno = 0;
    assert(shared_tb_open_packed_recover(&store, path, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == -1 && errno == EINVAL);
    assert(stat(path, &after) == 0 && after.st_size == before.st_size);
    errno = 0;
    assert(shared_tb_open_packed(&store, path) == -1 && errno == EINVAL);
    assert(stat(path, &after) == 0 && after.st_size == before.st_size);
    assert(unlink(path) == 0 && rmdir(dir) == 0);

    make_path(dir, path);
    assert(shared_tb_open_packed(&store, path) == 0);
    assert(add(&store, "legacy", "old") == 4096);
    shared_tb_close(&store);
    int fd = open(path, O_RDWR | O_CLOEXEC); assert(fd >= 0);
    const unsigned char zeros[8] = {0};
    assert(pwrite(fd, zeros, sizeof zeros, 8) == sizeof zeros);
    assert(fstat(fd, &before) == 0);
    assert(shared_tb_open_packed(&store, path) == 0);
    assert_found(&store, "legacy", "old");
    shared_tb_close(&store);
    assert(pwrite(fd, zeros, sizeof zeros, before.st_size) == sizeof zeros);
    assert(fstat(fd, &before) == 0);
    errno = 0;
    assert(shared_tb_open_packed_recover(&store, path, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == -1 && errno == EINVAL);
    assert(fstat(fd, &after) == 0 && after.st_size == before.st_size);
    close(fd);
    assert(unlink(path) == 0 && rmdir(dir) == 0);
}

int main(void) {
    test_killed_writer_recovery();
    test_partial_tail_trims_but_committed_corruption_refuses();
    test_write_error_rolls_back();
    test_size_marker_prevents_ambiguous_recovery();
    puts("shared_tb_recovery: ok");
    return 0;
}
