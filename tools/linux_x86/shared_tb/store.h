// SPDX-License-Identifier: GPL-3.0-or-later
#ifndef IDROID_SHARED_TB_STORE_H
#define IDROID_SHARED_TB_STORE_H

#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

/* Experimental append-only store. Caller must supply a private trusted
 * directory and a complete key. Offsets identify records consisting of a
 * 4096-byte header/key page followed by a 4096-byte code page. Mapping is
 * read-only, not executable.
 * This does not decide whether a TB is portable or safe to execute. */
enum {
    SHARED_TB_MAX_RECORDS = 262144,
    SHARED_TB_INDEX_SIZE = 524288,
    SHARED_TB_DEFAULT_PACKED_RECORD_SIZE = 2048,
    SHARED_TB_LARGE_PACKED_RECORD_SIZE = 4096,
};
typedef struct { uint64_t hash; off_t offset; } SharedTbIndexEntry;
typedef struct {
    int fd;
    off_t indexed_until;
    size_t record_size;
    int packed;
    pthread_mutex_t lock;
    SharedTbIndexEntry index[SHARED_TB_INDEX_SIZE];
} SharedTbStore;
int shared_tb_open(SharedTbStore *store, const char *path);
int shared_tb_open_packed(SharedTbStore *store, const char *path);
int shared_tb_open_packed_sized(SharedTbStore *store, const char *path, size_t record_size);
/* Writer-only startup: under exclusive flock, preserve committed prefix and
 * trim only a demonstrably uncommitted tail. Ambiguous corruption fails. */
int shared_tb_open_packed_recover(SharedTbStore *store, const char *path, size_t record_size);
/* Existing tagged packed store only. Uses O_RDONLY and LOCK_SH|LOCK_NB;
 * failure destroys the initialized mutex and leaves fd == -1. */
int shared_tb_try_open_packed_reader(SharedTbStore *store, const char *path, size_t record_size);
void shared_tb_close(SharedTbStore *store);
int shared_tb_intern(SharedTbStore *store, const void *key, size_t key_length,
                     const void *bytes, size_t length,
                     off_t *offset, int *reused);
/* Find the first record with an exact key. Callers must validate payload and
 * compatibility before importing or executing it. */
int shared_tb_find(SharedTbStore *store, const void *key, size_t key_length,
                   void *bytes, size_t capacity, size_t *length, off_t *offset);
/* Nonblocking lookup: EAGAIN means use private translation; it never waits for
 * the store mutex or another process's append lock. Record reads can still I/O. */
int shared_tb_try_find(SharedTbStore *store, const void *key, size_t key_length,
                       void *bytes, size_t capacity, size_t *length, off_t *offset);
void *shared_tb_map(SharedTbStore *store, off_t offset);
/* Map the containing packed page and return the payload address separately. */
void *shared_tb_map_packed(SharedTbStore *store, off_t offset, size_t key_length,
                           const void **payload);

#endif
