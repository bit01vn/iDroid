// SPDX-License-Identifier: GPL-3.0-or-later
// Nonblocking reader fallback checks for the experimental shared-TB store.
#define _GNU_SOURCE
#include "tools/linux_x86/shared_tb/store.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

typedef struct { char path[64]; SharedTbStore *store; } Fixture;

static unsigned wrapped_open_count;
static unsigned wrapped_flock_count;

int __real_open(const char *path, int flags, ...);
int __wrap_open(const char *path, int flags, ...) {
    mode_t mode = 0;
    if (flags & O_CREAT) {
        va_list args;
        va_start(args, flags);
        mode = (mode_t)va_arg(args, int);
        va_end(args);
    }
    wrapped_open_count++;
    return (flags & O_CREAT) ? __real_open(path, flags, mode) : __real_open(path, flags);
}

int __real_flock(int fd, int operation);
int __wrap_flock(int fd, int operation) {
    wrapped_flock_count++;
    return __real_flock(fd, operation);
}

static Fixture fixture_open(void) {
    Fixture fixture = {{0}, calloc(1, sizeof(SharedTbStore))};
    assert(fixture.store);
    strcpy(fixture.path, "/tmp/idroid-try-find-XXXXXX");
    int fd = mkstemp(fixture.path);
    assert(fd >= 0);
    close(fd);
    assert(shared_tb_open_packed(fixture.store, fixture.path) == 0);
    return fixture;
}

static void fixture_close(Fixture *fixture) {
    shared_tb_close(fixture->store);
    free(fixture->store);
    unlink(fixture->path);
}

static void publish(Fixture *fixture, const char *key, const char *value) {
    off_t offset; int reused;
    assert(shared_tb_intern(fixture->store, key, strlen(key), value,
                            strlen(value), &offset, &reused) == 0);
    assert(!reused);
}

static void test_mutex_busy_and_unlock_on_error(void) {
    Fixture fixture = fixture_open();
    publish(&fixture, "key", "value");
    char value[32]; size_t length; off_t offset;
    assert(pthread_mutex_lock(&fixture.store->lock) == 0);
    struct timespec before, after;
    assert(clock_gettime(CLOCK_MONOTONIC, &before) == 0);
    errno = 0;
    assert(shared_tb_try_find(fixture.store, "key", 3, value, sizeof value,
                              &length, &offset) == -1 && errno == EAGAIN);
    assert(clock_gettime(CLOCK_MONOTONIC, &after) == 0);
    assert((after.tv_sec - before.tv_sec) * 1000.0 +
           (after.tv_nsec - before.tv_nsec) / 1000000.0 < 100.0);
    assert(pthread_mutex_unlock(&fixture.store->lock) == 0);
    errno = 0;
    assert(shared_tb_try_find(fixture.store, "", 0, value, sizeof value,
                              &length, &offset) == -1 && errno == EINVAL);
    assert(shared_tb_try_find(fixture.store, "key", 3, value, sizeof value,
                              &length, &offset) == 0);
    assert(length == 5 && !memcmp(value, "value", length));
    fixture_close(&fixture);
}

static void test_unchanged_store_miss_skips_proc_fd_open_and_flock(void) {
    Fixture fixture = fixture_open();
    publish(&fixture, "present", "value");
    wrapped_open_count = wrapped_flock_count = 0;
    char value[32]; size_t length; off_t offset;
    errno = 0;
    assert(shared_tb_try_find(fixture.store, "absent", 6, value, sizeof value,
                              &length, &offset) == -1 && errno == ENOENT);
    assert(wrapped_open_count == 0);
    assert(wrapped_flock_count == 0);
    fixture_close(&fixture);
}

static void test_file_lock_busy_then_release(void) {
    Fixture reader = fixture_open();
    SharedTbStore *writer = calloc(1, sizeof *writer);
    assert(writer && shared_tb_open_packed(writer, reader.path) == 0);
    Fixture writer_fixture = {"", writer};
    publish(&writer_fixture, "late", "published");
    int lock_fd = open(reader.path, O_RDONLY | O_CLOEXEC);
    assert(lock_fd >= 0 && flock(lock_fd, LOCK_EX) == 0);
    char value[32]; size_t length; off_t offset;
    struct timespec before, after;
    assert(clock_gettime(CLOCK_MONOTONIC, &before) == 0);
    errno = 0;
    assert(shared_tb_try_find(reader.store, "late", 4, value, sizeof value,
                              &length, &offset) == -1 && errno == EAGAIN);
    assert(clock_gettime(CLOCK_MONOTONIC, &after) == 0);
    assert((after.tv_sec - before.tv_sec) * 1000.0 +
           (after.tv_nsec - before.tv_nsec) / 1000000.0 < 100.0);
    assert(flock(lock_fd, LOCK_UN) == 0);
    close(lock_fd);
    assert(shared_tb_try_find(reader.store, "late", 4, value, sizeof value,
                              &length, &offset) == 0);
    assert(length == 9 && !memcmp(value, "published", length));
    shared_tb_close(writer);
    free(writer);
    fixture_close(&reader);
}

static void test_partial_record_is_never_visible(void) {
    Fixture fixture = fixture_open();
    struct stat st;
    assert(fstat(fixture.store->fd, &st) == 0);
    int lock_fd = open(fixture.path, O_RDWR | O_CLOEXEC);
    assert(lock_fd >= 0 && flock(lock_fd, LOCK_EX) == 0);
    const char partial[] = {1, 0, 0, 0};
    assert(pwrite(fixture.store->fd, partial, sizeof partial, st.st_size) == sizeof partial);
    char value[32]; size_t length; off_t offset;
    errno = 0;
    assert(shared_tb_try_find(fixture.store, "partial", 7, value, sizeof value,
                              &length, &offset) == -1 && errno == EAGAIN);
    assert(flock(lock_fd, LOCK_UN) == 0);
    errno = 0;
    assert(shared_tb_try_find(fixture.store, "partial", 7, value, sizeof value,
                              &length, &offset) == -1 && errno == EINVAL);
    assert(ftruncate(fixture.store->fd, st.st_size) == 0);
    assert(shared_tb_try_find(fixture.store, "partial", 7, value, sizeof value,
                              &length, &offset) == -1 && errno == ENOENT);
    close(lock_fd);
    fixture_close(&fixture);
}

static void test_forked_reader_never_waits_for_parent_file_lock(void) {
    Fixture fixture = fixture_open();
    SharedTbStore *writer = calloc(1, sizeof *writer);
    assert(writer && shared_tb_open_packed(writer, fixture.path) == 0);
    Fixture writer_fixture = {"", writer};
    publish(&writer_fixture, "fork-key", "fork-value");
    shared_tb_close(writer);
    free(writer);
    int lock_fd = open(fixture.path, O_RDONLY | O_CLOEXEC);
    int reply[2], resume[2];
    assert(lock_fd >= 0 && pipe(reply) == 0 && pipe(resume) == 0);
    assert(flock(lock_fd, LOCK_EX) == 0);
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        close(reply[0]); close(resume[1]); close(lock_fd);
        char value[32], result = 'E'; size_t length; off_t offset;
        errno = 0;
        if (shared_tb_try_find(fixture.store, "fork-key", 8, value, sizeof value,
                               &length, &offset) != -1 || errno != EAGAIN) result = 'F';
        if (write(reply[1], &result, 1) != 1 || read(resume[0], &result, 1) != 1) _exit(2);
        result = shared_tb_try_find(fixture.store, "fork-key", 8, value, sizeof value,
                                    &length, &offset) == 0 && length == 10 &&
                 !memcmp(value, "fork-value", length) ? 'S' : 'F';
        if (write(reply[1], &result, 1) != 1) _exit(4);
        _exit(result == 'S' ? 0 : 3);
    }
    close(reply[1]); close(resume[0]);
    struct pollfd pfd = {.fd = reply[0], .events = POLLIN};
    assert(poll(&pfd, 1, 3000) == 1);
    char result;
    assert(read(reply[0], &result, 1) == 1 && result == 'E');
    assert(flock(lock_fd, LOCK_UN) == 0);
    close(lock_fd);
    assert(write(resume[1], "go", 1) == 1);
    assert(poll(&pfd, 1, 3000) == 1);
    assert(read(reply[0], &result, 1) == 1 && result == 'S');
    int status;
    assert(waitpid(child, &status, 0) == child && WIFEXITED(status) && WEXITSTATUS(status) == 0);
    close(reply[0]); close(resume[1]);
    fixture_close(&fixture);
}

int main(void) {
    test_mutex_busy_and_unlock_on_error();
    test_unchanged_store_miss_skips_proc_fd_open_and_flock();
    test_file_lock_busy_then_release();
    test_partial_record_is_never_visible();
    test_forked_reader_never_waits_for_parent_file_lock();
    puts("shared_tb_try_find: ok");
    return 0;
}
