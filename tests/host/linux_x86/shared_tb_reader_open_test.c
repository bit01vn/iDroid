// SPDX-License-Identifier: GPL-3.0-or-later
#define _GNU_SOURCE
#include "tools/linux_x86/shared_tb/store.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static SharedTbStore reader, writer;

static void make_path(char dir[64], char path[96]) {
    strcpy(dir, "/tmp/idroid-tb-reader-XXXXXX");
    assert(mkdtemp(dir));
    snprintf(path, 96, "%s/pool", dir);
}

static off_t add(const char *key, const char *value) {
    off_t offset; int reused;
    assert(shared_tb_intern(&writer, key, strlen(key), value, strlen(value), &offset, &reused) == 0);
    assert(!reused);
    return offset;
}

static void test_contention_and_append_visibility(void) {
    char dir[64], path[96]; make_path(dir, path);
    assert(shared_tb_open_packed(&writer, path) == 0);
    add("first", "visible");
    int lock_fd = open(path, O_RDONLY | O_CLOEXEC);
    assert(lock_fd >= 0 && flock(lock_fd, LOCK_EX) == 0);
    struct timespec before, after;
    assert(clock_gettime(CLOCK_MONOTONIC, &before) == 0);
    errno = 0;
    assert(shared_tb_try_open_packed_reader(&reader, path, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == -1 && errno == EAGAIN);
    assert(clock_gettime(CLOCK_MONOTONIC, &after) == 0);
    assert((after.tv_sec - before.tv_sec) * 1000.0 +
           (after.tv_nsec - before.tv_nsec) / 1000000.0 < 100.0);
    assert(flock(lock_fd, LOCK_UN) == 0);
    close(lock_fd);
    assert(shared_tb_try_open_packed_reader(&reader, path, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == 0);
    assert((fcntl(reader.fd, F_GETFL) & O_ACCMODE) == O_RDONLY);
    char value[32]; size_t length; off_t offset;
    assert(shared_tb_try_find(&reader, "first", 5, value, sizeof value, &length, &offset) == 0);
    assert(length == 7 && !memcmp(value, "visible", length));
    assert(add("second", "later") == 4096 + 2048);
    assert(shared_tb_try_find(&reader, "second", 6, value, sizeof value, &length, &offset) == 0);
    assert(length == 5 && !memcmp(value, "later", length));
    shared_tb_close(&reader);
    shared_tb_close(&writer);
    assert(unlink(path) == 0 && rmdir(dir) == 0);
}

static void test_failures_do_not_create_or_accept_ambiguous_files(void) {
    char dir[64], path[96], missing[96], linkpath[96]; make_path(dir, path);
    snprintf(missing, sizeof missing, "%s/missing", dir);
    errno = 0;
    assert(shared_tb_try_open_packed_reader(&reader, missing, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == -1 && errno == ENOENT);
    assert(access(missing, F_OK) == -1 && errno == ENOENT);

    snprintf(linkpath, sizeof linkpath, "%s/link", dir);
    assert(symlink(missing, linkpath) == 0);
    errno = 0;
    assert(shared_tb_try_open_packed_reader(&reader, linkpath, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == -1 && errno == ELOOP);
    assert(unlink(linkpath) == 0);

    assert(shared_tb_open_packed_sized(&writer, path, SHARED_TB_LARGE_PACKED_RECORD_SIZE) == 0);
    add("large", "payload");
    shared_tb_close(&writer);
    struct stat before, after;
    assert(stat(path, &before) == 0);
    errno = 0;
    assert(shared_tb_try_open_packed_reader(&reader, path, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE) == -1 && errno == EINVAL);
    assert(stat(path, &after) == 0 && after.st_size == before.st_size);

    assert(chmod(path, 0644) == 0);
    errno = 0;
    assert(shared_tb_try_open_packed_reader(&reader, path, SHARED_TB_LARGE_PACKED_RECORD_SIZE) == -1 && errno == EPERM);
    assert(chmod(path, 0600) == 0);

    int fd = open(path, O_RDWR | O_CLOEXEC); assert(fd >= 0);
    const unsigned char zero_marker[8] = {0};
    assert(pwrite(fd, "NOPE", 4, 8) == 4);
    errno = 0;
    assert(shared_tb_try_open_packed_reader(&reader, path, SHARED_TB_LARGE_PACKED_RECORD_SIZE) == -1 && errno == EINVAL);
    assert(pwrite(fd, zero_marker, sizeof zero_marker, 8) == sizeof zero_marker);
    errno = 0;
    assert(shared_tb_try_open_packed_reader(&reader, path, SHARED_TB_LARGE_PACKED_RECORD_SIZE) == -1 && errno == EINVAL);
    assert(pwrite(fd, "NOPE", 4, 0) == 4);
    errno = 0;
    assert(shared_tb_try_open_packed_reader(&reader, path, SHARED_TB_LARGE_PACKED_RECORD_SIZE) == -1 && errno == EINVAL);
    close(fd);
    assert(unlink(path) == 0 && rmdir(dir) == 0);
}

int main(void) {
    test_contention_and_append_visibility();
    test_failures_do_not_create_or_accept_ambiguous_files();
    puts("shared_tb_reader_open: ok");
    return 0;
}
