// SPDX-License-Identifier: GPL-3.0-or-later

#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <sys/eventfd.h>
#include <sys/mman.h>
#include <unistd.h>

// A proposed exec-validation worker needs a private descriptor table while
// retaining the parent's address space and live allocator/locks. Check both
// Linux's table isolation and the translator's per-descriptor bookkeeping.
static pthread_barrier_t descriptor_ready;
static pthread_barrier_t inspection_complete;
static int inspected_descriptor;
static int worker_error;

static void *inspect_private_table(void *unused) {
  (void)unused;
  if (unshare(CLONE_FILES) != 0) {
    worker_error = errno;
  } else if (close(inspected_descriptor) != 0) {
    worker_error = errno;
  } else {
    int counter = eventfd(0, EFD_CLOEXEC);
    if (counter < 0) {
      worker_error = errno;
    } else {
      if (counter != inspected_descriptor && dup2(counter, inspected_descriptor) < 0)
        worker_error = errno;
      // Keep the private eventfd alive while the parent reads its ordinary
      // file at the same descriptor index. This must not select eventfd I/O
      // translation for that unrelated file.
      pthread_barrier_wait(&descriptor_ready);
      pthread_barrier_wait(&inspection_complete);
      close(counter);
      return NULL;
    }
  }
  pthread_barrier_wait(&descriptor_ready);
  pthread_barrier_wait(&inspection_complete);
  return NULL;
}

int main(void) {
  inspected_descriptor = memfd_create("private-files-control", MFD_CLOEXEC);
  if (inspected_descriptor < 0 || write(inspected_descriptor, "X", 1) != 1 ||
      lseek(inspected_descriptor, 0, SEEK_SET) != 0) {
    perror("prepare ordinary file");
    return 1;
  }
  int error = pthread_barrier_init(&descriptor_ready, NULL, 2);
  if (!error) error = pthread_barrier_init(&inspection_complete, NULL, 2);
  pthread_t worker;
  if (!error) error = pthread_create(&worker, NULL, inspect_private_table, NULL);
  if (error) {
    errno = error;
    perror("create private-table worker");
    return 1;
  }
  pthread_barrier_wait(&descriptor_ready);
  char value = 0;
  ssize_t received = read(inspected_descriptor, &value, 1);
  int read_error = received < 0 ? errno : 0;
  pthread_barrier_wait(&inspection_complete);
  error = pthread_join(worker, NULL);
  close(inspected_descriptor);
  pthread_barrier_destroy(&descriptor_ready);
  pthread_barrier_destroy(&inspection_complete);
  int passed = !error && !worker_error && received == 1 && value == 'X';
  printf("%s: private-thread file table: worker errno=%d, ordinary-file read=%zd errno=%d value=%d\n",
         passed ? "PASS" : "FAIL", worker_error, received, read_error, value);
  return passed ? 0 : 1;
}
