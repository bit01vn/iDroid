// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "store.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

enum { PAGE_BYTES = 4096, RECORD_BYTES = 2 * PAGE_BYTES, HEADER_BYTES = 16,
       MAX_KEY = PAGE_BYTES - HEADER_BYTES, MAX_CODE = PAGE_BYTES,
       PACKED_SIZE_MARKER_OFFSET = 8,
       MAX_RECORDS = SHARED_TB_MAX_RECORDS, INDEX_SIZE = SHARED_TB_INDEX_SIZE };
static const unsigned char magic[8] = {'I','D','T','B',3,0,0,0};
static const unsigned char packed_magic[8] = {'I','D','T','P',1,0,0,0};
static const unsigned char packed_size_tag[4] = {'S','Z','E','1'};

static void set_packed_size_marker(unsigned char *header, size_t record_size) {
    uint32_t size = (uint32_t)record_size;
    memcpy(header + PACKED_SIZE_MARKER_OFFSET, packed_size_tag, sizeof packed_size_tag);
    memcpy(header + PACKED_SIZE_MARKER_OFFSET + sizeof packed_size_tag, &size, sizeof size);
}

static int packed_size_marker_matches(const unsigned char *header, size_t record_size) {
    uint32_t size;
    if (memcmp(header + PACKED_SIZE_MARKER_OFFSET, packed_size_tag, sizeof packed_size_tag))
        return 0;
    memcpy(&size, header + PACKED_SIZE_MARKER_OFFSET + sizeof packed_size_tag, sizeof size);
    return size == record_size;
}

static int packed_size_marker_unset(const unsigned char *header) {
    static const unsigned char empty[8] = {0};
    return !memcmp(header + PACKED_SIZE_MARKER_OFFSET, empty, sizeof empty);
}

static uint64_t hash_bytes(uint64_t hash, const void *data, size_t size) {
    const unsigned char *p = data;
    for (size_t i = 0; i < size; i++) hash = (hash ^ p[i]) * UINT64_C(1099511628211);
    return hash;
}

static void index_insert(SharedTbStore *store, uint64_t hash, off_t offset) {
    size_t i = hash % INDEX_SIZE;
    while (store->index[i].offset) i = (i + 1) % INDEX_SIZE;
    store->index[i] = (SharedTbIndexEntry){hash, offset};
}

static int read_all(int fd, void *buffer, size_t size, off_t offset) {
    unsigned char *p = buffer;
    while (size) {
        ssize_t n = pread(fd, p, size, offset);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) { errno = EIO; return -1; }
        p += n; size -= (size_t)n; offset += n;
    }
    return 0;
}

static int write_all(int fd, const void *buffer, size_t size, off_t offset) {
    const unsigned char *p = buffer;
    while (size) {
        ssize_t n = pwrite(fd, p, size, offset);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) { errno = EIO; return -1; }
        p += n; size -= (size_t)n; offset += n;
    }
    return 0;
}

static int validate_record_header(const SharedTbStore *store, uint32_t n, uint32_t k) {
    if (!n || !k || k > MAX_KEY || n > MAX_CODE ||
        (store->packed && (k > store->record_size - HEADER_BYTES ||
         n > store->record_size - HEADER_BYTES - k))) {
        errno = EINVAL;
        return -1;
    }
    return 0;
}

static int validate_store_size(const SharedTbStore *store, off_t size) {
    if (size < PAGE_BYTES || (!store->packed && size % PAGE_BYTES) ||
        (size - PAGE_BYTES) % store->record_size ||
        (size - PAGE_BYTES) / store->record_size > MAX_RECORDS) {
        errno = EINVAL;
        return -1;
    }
    return 0;
}

static int refresh_index(SharedTbStore *store, off_t size) {
    unsigned char header[HEADER_BYTES];
    if (store->indexed_until > size) { errno = EINVAL; return -1; }
    while (store->indexed_until < size) {
        uint32_t n, k; uint64_t hash;
        if (read_all(store->fd, header, sizeof header, store->indexed_until) < 0) return -1;
        memcpy(&n, header, sizeof n); memcpy(&k, header + 4, sizeof k);
        memcpy(&hash, header + 8, sizeof hash);
        if (validate_record_header(store, n, k) < 0) return -1;
        index_insert(store, hash, store->indexed_until);
        store->indexed_until += store->record_size;
    }
    return 0;
}

static int open_store(SharedTbStore *store, const char *path, int packed, size_t packed_record_size) {
    struct stat st;
    unsigned char header[PAGE_BYTES] = {0};
    if (packed && packed_record_size != SHARED_TB_DEFAULT_PACKED_RECORD_SIZE &&
        packed_record_size != SHARED_TB_LARGE_PACKED_RECORD_SIZE) {
        errno = EINVAL;
        return -1;
    }
    memset(store, 0, sizeof *store);
    store->fd = -1;
    store->indexed_until = PAGE_BYTES;
    store->record_size = packed ? packed_record_size : RECORD_BYTES;
    store->packed = packed;
    pthread_mutex_init(&store->lock, NULL);
    const unsigned char *expected_magic = packed ? packed_magic : magic;
    int fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) return -1;
    if (flock(fd, LOCK_EX) < 0) goto fail;
    if (fstat(fd, &st) < 0) goto unlock_fail;
    if (!S_ISREG(st.st_mode) || st.st_uid != geteuid() || (st.st_mode & 077)) {
        errno = EPERM; goto unlock_fail;
    }
    if (!st.st_size) {
        memcpy(header, expected_magic, sizeof magic);
        if (packed) set_packed_size_marker(header, packed_record_size);
        if (write_all(fd, header, sizeof header, 0) < 0) goto unlock_fail;
    } else if (st.st_size < PAGE_BYTES || (!packed && st.st_size % PAGE_BYTES) ||
               (st.st_size - PAGE_BYTES) % store->record_size ||
               (st.st_size - PAGE_BYTES) / store->record_size > MAX_RECORDS ||
               read_all(fd, header, sizeof header, 0) < 0 ||
               memcmp(header, expected_magic, sizeof magic)) {
        errno = EINVAL; goto unlock_fail;
    }
    if (packed && !packed_size_marker_unset(header) &&
        !packed_size_marker_matches(header, packed_record_size)) {
        errno = EINVAL; goto unlock_fail;
    }
    flock(fd, LOCK_UN);
    store->fd = fd;
    return 0;
unlock_fail:
    {
    int saved_errno = errno;
    flock(fd, LOCK_UN);
    errno = saved_errno;
    }
fail:
    {
    int saved_errno = errno;
    close(fd);
    errno = saved_errno;
    }
    return -1;
}

int shared_tb_open(SharedTbStore *store, const char *path) {
    return open_store(store, path, 0, 0);
}

int shared_tb_open_packed(SharedTbStore *store, const char *path) {
    return open_store(store, path, 1, SHARED_TB_DEFAULT_PACKED_RECORD_SIZE);
}

int shared_tb_open_packed_sized(SharedTbStore *store, const char *path, size_t record_size) {
    return open_store(store, path, 1, record_size);
}

int shared_tb_open_packed_recover(SharedTbStore *store, const char *path, size_t record_size) {
    struct stat st;
    unsigned char header[PAGE_BYTES] = {0};
    if (record_size != SHARED_TB_DEFAULT_PACKED_RECORD_SIZE &&
        record_size != SHARED_TB_LARGE_PACKED_RECORD_SIZE) {
        errno = EINVAL;
        return -1;
    }
    memset(store, 0, sizeof *store);
    store->fd = -1;
    store->indexed_until = PAGE_BYTES;
    store->record_size = record_size;
    store->packed = 1;
    int mutex_error = pthread_mutex_init(&store->lock, NULL);
    if (mutex_error) { errno = mutex_error; return -1; }
    int fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) goto fail_mutex;
    if (flock(fd, LOCK_EX) < 0) goto fail_fd;
    if (fstat(fd, &st) < 0) goto fail_locked;
    if (!S_ISREG(st.st_mode) || st.st_uid != geteuid() || (st.st_mode & 077)) {
        errno = EPERM; goto fail_locked;
    }
    if (!st.st_size) {
        memcpy(header, packed_magic, sizeof packed_magic);
        set_packed_size_marker(header, record_size);
        if (write_all(fd, header, sizeof header, 0) < 0) goto fail_locked;
        st.st_size = PAGE_BYTES;
    } else if (st.st_size < PAGE_BYTES ||
               read_all(fd, header, sizeof header, 0) < 0 ||
               memcmp(header, packed_magic, sizeof packed_magic) ||
               !packed_size_marker_matches(header, record_size)) {
        errno = EINVAL; goto fail_locked;
    }

    off_t body_size = st.st_size - PAGE_BYTES;
    off_t full_records = body_size / (off_t)record_size;
    size_t tail = (size_t)(body_size % (off_t)record_size);
    if (full_records > MAX_RECORDS) { errno = EINVAL; goto fail_locked; }
    off_t valid_end = PAGE_BYTES + full_records * (off_t)record_size;
    if (tail) {
        uint32_t committed = 0;
        size_t prefix = tail < sizeof committed ? tail : sizeof committed;
        unsigned char length_bytes[sizeof committed] = {0};
        if (read_all(fd, length_bytes, prefix, valid_end) < 0) goto fail_locked;
        memcpy(&committed, length_bytes, prefix);
        if (committed) { errno = EINVAL; goto fail_locked; }
    }

    unsigned char record[RECORD_BYTES];
    unsigned char key[MAX_KEY];
    for (off_t i = 0; i < full_records; i++) {
        off_t pos = PAGE_BYTES + i * (off_t)record_size;
        uint32_t n, k;
        uint64_t stored_hash;
        if (read_all(fd, record, record_size, pos) < 0) goto fail_locked;
        memcpy(&n, record, sizeof n);
        memcpy(&k, record + 4, sizeof k);
        memcpy(&stored_hash, record + 8, sizeof stored_hash);
        if (!n) {
            if (i != full_records - 1) { errno = EINVAL; goto fail_locked; }
            valid_end = pos;
            full_records--;
            break;
        }
        if (validate_record_header(store, n, k) < 0 ||
            read_all(fd, key, k, pos + HEADER_BYTES) < 0 ||
            hash_bytes(UINT64_C(14695981039346656037), key, k) != stored_hash) {
            errno = EINVAL;
            goto fail_locked;
        }
        index_insert(store, stored_hash, pos);
        store->indexed_until = pos + (off_t)record_size;
    }
    if (store->indexed_until != valid_end) { errno = EINVAL; goto fail_locked; }
    if (st.st_size != valid_end && ftruncate(fd, valid_end) < 0) goto fail_locked;
    store->fd = fd;
    flock(fd, LOCK_UN);
    return 0;

fail_locked:
    {
    int saved_errno = errno;
    flock(fd, LOCK_UN);
    errno = saved_errno;
    }
fail_fd:
    {
    int saved_errno = errno;
    close(fd);
    errno = saved_errno;
    }
fail_mutex:
    {
    int saved_errno = errno;
    pthread_mutex_destroy(&store->lock);
    store->fd = -1;
    errno = saved_errno;
    }
    return -1;
}

int shared_tb_try_open_packed_reader(SharedTbStore *store, const char *path, size_t record_size) {
    struct stat st;
    unsigned char header[PAGE_BYTES];
    unsigned char record[RECORD_BYTES];
    unsigned char key[MAX_KEY];
    if (record_size != SHARED_TB_DEFAULT_PACKED_RECORD_SIZE &&
        record_size != SHARED_TB_LARGE_PACKED_RECORD_SIZE) {
        errno = EINVAL;
        return -1;
    }
    memset(store, 0, sizeof *store);
    store->fd = -1;
    store->indexed_until = PAGE_BYTES;
    store->record_size = record_size;
    store->packed = 1;
    int mutex_error = pthread_mutex_init(&store->lock, NULL);
    if (mutex_error) { errno = mutex_error; return -1; }
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) goto fail_mutex;
    if (flock(fd, LOCK_SH | LOCK_NB) < 0) goto fail_fd;
    if (fstat(fd, &st) < 0) goto fail_locked;
    if (!S_ISREG(st.st_mode) || st.st_uid != geteuid() || (st.st_mode & 077)) {
        errno = EPERM; goto fail_locked;
    }
    if (st.st_size < PAGE_BYTES ||
        (st.st_size - PAGE_BYTES) % (off_t)record_size ||
        (st.st_size - PAGE_BYTES) / (off_t)record_size > MAX_RECORDS) {
        errno = EINVAL; goto fail_locked;
    }
    if (read_all(fd, header, sizeof header, 0) < 0) goto fail_locked;
    if (memcmp(header, packed_magic, sizeof packed_magic) ||
        !packed_size_marker_matches(header, record_size)) {
        errno = EINVAL; goto fail_locked;
    }
    for (off_t pos = PAGE_BYTES; pos < st.st_size; pos += (off_t)record_size) {
        uint32_t n, k;
        uint64_t hash;
        if (read_all(fd, record, record_size, pos) < 0) goto fail_locked;
        memcpy(&n, record, sizeof n);
        memcpy(&k, record + 4, sizeof k);
        memcpy(&hash, record + 8, sizeof hash);
        if (validate_record_header(store, n, k) < 0) goto fail_locked;
        if (read_all(fd, key, k, pos + HEADER_BYTES) < 0) goto fail_locked;
        if (hash_bytes(UINT64_C(14695981039346656037), key, k) != hash) {
            errno = EINVAL; goto fail_locked;
        }
        index_insert(store, hash, pos);
        store->indexed_until = pos + (off_t)record_size;
    }
    store->fd = fd;
    if (flock(fd, LOCK_UN) < 0) {
        store->fd = -1;
        goto fail_fd;
    }
    return 0;

fail_locked:
    {
    int saved_errno = errno;
    flock(fd, LOCK_UN);
    errno = saved_errno;
    }
fail_fd:
    {
    int saved_errno = errno;
    close(fd);
    errno = saved_errno;
    }
fail_mutex:
    {
    int saved_errno = errno;
    pthread_mutex_destroy(&store->lock);
    store->fd = -1;
    errno = saved_errno;
    }
    return -1;
}

void shared_tb_close(SharedTbStore *store) {
    if (store->fd >= 0) close(store->fd);
    store->fd = -1;
    pthread_mutex_destroy(&store->lock);
}

int shared_tb_intern(SharedTbStore *store, const void *key, size_t key_length,
                     const void *bytes, size_t length,
                     off_t *offset, int *reused) {
    unsigned char record[RECORD_BYTES];
    struct stat st;
    if (!key_length || !length || key_length > MAX_KEY || length > MAX_CODE ||
        (store->packed && (key_length > store->record_size - HEADER_BYTES ||
         length > store->record_size - HEADER_BYTES - key_length))) {
        errno = EINVAL; return -1;
    }
    /* Serialize threads in-process before taking cross-process flock. */
    pthread_mutex_lock(&store->lock);
    uint64_t hash = hash_bytes(UINT64_C(14695981039346656037), key, key_length);
    /* Fast-path: immutable published records in our local index need no flock. */
    size_t fast_slot = hash % INDEX_SIZE;
    for (size_t probed = 0; probed < INDEX_SIZE && store->index[fast_slot].offset; ++probed) {
        off_t pos = store->index[fast_slot].offset;
        if (store->index[fast_slot].hash == hash) {
            uint32_t n, k;
            if (read_all(store->fd, record, store->record_size, pos) == 0) {
                memcpy(&n, record, sizeof n);
                memcpy(&k, record + 4, sizeof k);
                if (validate_record_header(store, n, k) == 0 &&
                    n == length && k == key_length &&
                    !memcmp(record + HEADER_BYTES, key, key_length) &&
                    !memcmp(record + (store->packed ? HEADER_BYTES + k : PAGE_BYTES), bytes, length)) {
                    *offset = pos;
                    *reused = 1;
                    pthread_mutex_unlock(&store->lock);
                    return 0;
                }
            }
        }
        fast_slot = (fast_slot + 1) % INDEX_SIZE;
    }
    char fd_path[64];
    snprintf(fd_path, sizeof fd_path, "/proc/self/fd/%d", store->fd);
    int lock_fd = open(fd_path, O_RDWR | O_CLOEXEC);
    if (lock_fd < 0) { pthread_mutex_unlock(&store->lock); return -1; }
    if (flock(lock_fd, LOCK_EX) < 0) { close(lock_fd); pthread_mutex_unlock(&store->lock); return -1; }
    int result = -1;
    if (fstat(store->fd, &st) < 0 || st.st_size < PAGE_BYTES ||
        (st.st_size - PAGE_BYTES) % store->record_size ||
        (st.st_size - PAGE_BYTES) / store->record_size > MAX_RECORDS) {
        errno = EINVAL; goto done;
    }
    if (refresh_index(store, st.st_size) < 0) goto done;
    size_t slot = hash % INDEX_SIZE;
    while (store->index[slot].offset) {
        off_t pos = store->index[slot].offset;
        if (store->index[slot].hash == hash) {
            uint32_t n, k;
            if (read_all(store->fd, record, store->record_size, pos) < 0) goto done;
            memcpy(&n, record, sizeof n);
            memcpy(&k, record + 4, sizeof k);
            if (!n || !k || k > MAX_KEY || n > MAX_CODE ||
                (store->packed && (k > store->record_size - HEADER_BYTES ||
                 n > store->record_size - HEADER_BYTES - k))) { errno = EINVAL; goto done; }
            if (n == length && k == key_length &&
                !memcmp(record + HEADER_BYTES, key, key_length) &&
                !memcmp(record + (store->packed ? HEADER_BYTES + k : PAGE_BYTES), bytes, length)) {
                *offset = pos; *reused = 1; result = 0; goto done;
            }
        }
        slot = (slot + 1) % INDEX_SIZE;
    }
    if ((st.st_size - PAGE_BYTES) / store->record_size >= MAX_RECORDS) { errno = ENOSPC; goto done; }
    memset(record, 0, sizeof record);
    uint32_t n = (uint32_t)length;
    uint32_t k = (uint32_t)key_length;
    memcpy(record + 4, &k, sizeof k);
    memcpy(record + 8, &hash, sizeof hash);
    memcpy(record + HEADER_BYTES, key, key_length);
    memcpy(record + (store->packed ? HEADER_BYTES + key_length : PAGE_BYTES), bytes, length);
    if (write_all(store->fd, record, store->record_size, st.st_size) < 0) {
        /* A partial final page is never published and must be removed. */
        int write_errno = errno;
        if (ftruncate(store->fd, st.st_size) == 0) errno = write_errno;
        goto done;
    }
    /* Zero length is an unpublished/abandoned record. Commit it last. */
    if (write_all(store->fd, &n, sizeof n, st.st_size) < 0) {
        int write_errno = errno;
        if (ftruncate(store->fd, st.st_size) == 0) errno = write_errno;
        goto done;
    }
    index_insert(store, hash, st.st_size);
    store->indexed_until = st.st_size + store->record_size;
    *offset = st.st_size; *reused = 0; result = 0;
done:
    {
    int saved_errno = errno;
    flock(lock_fd, LOCK_UN);
    close(lock_fd);
    pthread_mutex_unlock(&store->lock);
    errno = saved_errno;
    }
    return result;
}

static int find_in_index(SharedTbStore *store, uint64_t hash,
                         const void *key, size_t key_length,
                         void *bytes, size_t capacity,
                         size_t *length, off_t *offset,
                         unsigned char *record) {
    size_t slot = hash % INDEX_SIZE;
    for (size_t probed = 0; probed < INDEX_SIZE && store->index[slot].offset; ++probed) {
        off_t pos = store->index[slot].offset;
        if (store->index[slot].hash == hash) {
            uint32_t n, k;
            if (read_all(store->fd, record, store->record_size, pos) < 0) return -1;
            memcpy(&n, record, sizeof n);
            memcpy(&k, record + 4, sizeof k);
            if (validate_record_header(store, n, k) < 0) return -1;
            if (k == key_length && !memcmp(record + HEADER_BYTES, key, k)) {
                if (n > capacity) { errno = ENOSPC; return -1; }
                memcpy(bytes, record + (store->packed ? HEADER_BYTES + k : PAGE_BYTES), n);
                *length = n;
                *offset = pos;
                return 0;
            }
        }
        slot = (slot + 1) % INDEX_SIZE;
    }
    return 1;
}

static int shared_tb_find_locked(SharedTbStore *store, const void *key, size_t key_length,
                                 void *bytes, size_t capacity, size_t *length, off_t *offset,
                                 int nonblocking) {
    unsigned char record[RECORD_BYTES];
    struct stat st;
    char fd_path[64];
    if (!key_length || key_length > MAX_KEY) { errno = EINVAL; return -1; }
    uint64_t hash = hash_bytes(UINT64_C(14695981039346656037), key, key_length);
    /* Records are immutable once published. On an in-memory index hit, verify
     * the key directly via pread without taking flock or calling fstat. */
    int rc = find_in_index(store, hash, key, key_length, bytes, capacity, length, offset, record);
    if (rc <= 0) return rc;
    if (nonblocking) {
        /* Avoid opening/flocking a second fd for the common unchanged-store miss.
         * A changed size still goes through LOCK_NB before validation because a
         * writer may currently be appending an uncommitted tail. */
        if (fstat(store->fd, &st) < 0) return -1;
        if (st.st_size == store->indexed_until) { errno = ENOENT; return -1; }
    } else {
        if (fstat(store->fd, &st) < 0 || validate_store_size(store, st.st_size) < 0) {
            errno = EINVAL; return -1;
        }
        if (st.st_size == store->indexed_until) { errno = ENOENT; return -1; }
    }
    snprintf(fd_path, sizeof fd_path, "/proc/self/fd/%d", store->fd);
    int lock_fd = open(fd_path, O_RDONLY | O_CLOEXEC);
    if (lock_fd < 0) return -1;
    if (flock(lock_fd, LOCK_SH | (nonblocking ? LOCK_NB : 0)) < 0) {
        int saved_errno = errno;
        close(lock_fd);
        if (nonblocking && (saved_errno == EWOULDBLOCK || saved_errno == EAGAIN))
            saved_errno = EAGAIN;
        errno = saved_errno;
        return -1;
    }
    int result = -1;
    if (fstat(store->fd, &st) < 0 || validate_store_size(store, st.st_size) < 0) {
        errno = EINVAL; goto done;
    }
    if (st.st_size == store->indexed_until) { errno = ENOENT; goto done; }
    if (refresh_index(store, st.st_size) < 0) goto done;
    rc = find_in_index(store, hash, key, key_length, bytes, capacity, length, offset, record);
    if (rc == 1) { errno = ENOENT; goto done; }
    result = rc;
done:
    { int saved_errno = errno; flock(lock_fd, LOCK_UN); close(lock_fd); errno = saved_errno; }
    return result;
}

int shared_tb_find(SharedTbStore *store, const void *key, size_t key_length,
                   void *bytes, size_t capacity, size_t *length, off_t *offset) {
    /* The index and indexed_until are mutated by both intern and cache misses.
     * Keep the same lock order as intern: process mutex, then file flock. */
    pthread_mutex_lock(&store->lock);
    int result = shared_tb_find_locked(store, key, key_length, bytes, capacity,
                                       length, offset, 0);
    int saved_errno = errno;
    pthread_mutex_unlock(&store->lock);
    errno = saved_errno;
    return result;
}

int shared_tb_try_find(SharedTbStore *store, const void *key, size_t key_length,
                       void *bytes, size_t capacity, size_t *length, off_t *offset) {
    int lock_result = pthread_mutex_trylock(&store->lock);
    if (lock_result) {
        errno = lock_result == EBUSY ? EAGAIN : lock_result;
        return -1;
    }
    int result = shared_tb_find_locked(store, key, key_length, bytes, capacity,
                                       length, offset, 1);
    int saved_errno = errno;
    pthread_mutex_unlock(&store->lock);
    errno = saved_errno;
    return result;
}

void *shared_tb_map(SharedTbStore *store, off_t offset) {
    struct stat st;
    uint32_t n, k;
    char fd_path[64];
    snprintf(fd_path, sizeof fd_path, "/proc/self/fd/%d", store->fd);
    int lock_fd = open(fd_path, O_RDONLY | O_CLOEXEC);
    if (lock_fd < 0) return MAP_FAILED;
    if (flock(lock_fd, LOCK_SH) < 0) { close(lock_fd); return MAP_FAILED; }
    if (store->packed || offset < PAGE_BYTES || (offset - PAGE_BYTES) % RECORD_BYTES || fstat(store->fd, &st) < 0 ||
        offset > st.st_size || st.st_size - offset < RECORD_BYTES ||
        read_all(store->fd, &n, sizeof n, offset) < 0 ||
        read_all(store->fd, &k, sizeof k, offset + 4) < 0 ||
        !n || !k || k > MAX_KEY || n > MAX_CODE) {
        flock(lock_fd, LOCK_UN); close(lock_fd); errno = EINVAL; return MAP_FAILED;
    }
    void *result = mmap(NULL, PAGE_BYTES, PROT_READ, MAP_SHARED, store->fd, offset + PAGE_BYTES);
    int saved_errno = errno;
    flock(lock_fd, LOCK_UN);
    close(lock_fd);
    errno = saved_errno;
    return result;
}

void *shared_tb_map_packed(SharedTbStore *store, off_t offset, size_t key_length,
                           const void **payload) {
    struct stat st; uint32_t n, k;
    char fd_path[64];
    if (!store->packed || offset < PAGE_BYTES || (offset - PAGE_BYTES) % store->record_size) {
        errno = EINVAL; return MAP_FAILED;
    }
    snprintf(fd_path, sizeof fd_path, "/proc/self/fd/%d", store->fd);
    int lock_fd = open(fd_path, O_RDONLY | O_CLOEXEC);
    if (lock_fd < 0) return MAP_FAILED;
    if (flock(lock_fd, LOCK_SH) < 0) { close(lock_fd); return MAP_FAILED; }
    if (fstat(store->fd, &st) < 0 || offset > st.st_size ||
        st.st_size - offset < (off_t)store->record_size ||
        read_all(store->fd, &n, sizeof n, offset) < 0 ||
        read_all(store->fd, &k, sizeof k, offset + 4) < 0 ||
        !n || k != key_length || k > store->record_size - HEADER_BYTES ||
        n > store->record_size - HEADER_BYTES - k) {
        flock(lock_fd, LOCK_UN); close(lock_fd); errno = EINVAL; return MAP_FAILED;
    }
    off_t page = offset & ~(off_t)(PAGE_BYTES - 1);
    void *result = mmap(NULL, PAGE_BYTES, PROT_READ, MAP_SHARED, store->fd, page);
    int saved_errno = errno;
    if (result != MAP_FAILED) *payload = (const unsigned char *)result + (offset - page) + HEADER_BYTES + k;
    flock(lock_fd, LOCK_UN); close(lock_fd); errno = saved_errno;
    return result;
}
