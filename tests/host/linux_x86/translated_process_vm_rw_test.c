// SPDX-License-Identifier: GPL-3.0-or-later

#define _GNU_SOURCE
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/uio.h>
#include <sys/wait.h>
#include <unistd.h>

static int fail(const char* what) {
  fprintf(stderr, "translated_process_vm_rw_test: %s (errno=%d: %s)\n", what, errno, strerror(errno));
  return 1;
}

int main(void) {
  const pid_t self = getpid();

  // 1. Self process_vm_readv must copy live memory bytes (used by ikernel memobj::make_entry).
  static const char expected[] = "IDROID_PROCESS_VM_READV_OK_27_2_1";
  char dst[sizeof(expected)] = {0};
  struct iovec local = {dst, sizeof(dst)};
  struct iovec remote = {(void*)expected, sizeof(expected)};
  errno = 0;
  ssize_t got = process_vm_readv(self, &local, 1, &remote, 1, 0);
  if (got != (ssize_t)sizeof(expected)) return fail("self process_vm_readv size mismatch");
  if (memcmp(dst, expected, sizeof(expected)) != 0) return fail("self process_vm_readv data mismatch");

  // 2. Self process_vm_readv on PROT_NONE memory must return -1 with EFAULT (not ENOSYS).
  const long page_size = sysconf(_SC_PAGESIZE);
  void* unreadable = mmap(NULL, (size_t)page_size, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (unreadable == MAP_FAILED) return fail("mmap PROT_NONE");
  struct iovec bad_remote = {unreadable, (size_t)page_size};
  char scratch[16] = {0};
  struct iovec scratch_local = {scratch, sizeof(scratch)};
  errno = 0;
  got = process_vm_readv(self, &scratch_local, 1, &bad_remote, 1, 0);
  const int bad_err = errno;
  munmap(unreadable, (size_t)page_size);
  if (got != -1 || bad_err != EFAULT) {
    fprintf(stderr, "translated_process_vm_rw_test: expected -1/EFAULT on PROT_NONE, got %zd errno=%d\n",
            got, bad_err);
    return 1;
  }

  // 3. Self process_vm_writev must update target bytes cleanly.
  char target_buf[sizeof(expected)] = {0};
  struct iovec write_local = {(void*)expected, sizeof(expected)};
  struct iovec write_remote = {target_buf, sizeof(target_buf)};
  errno = 0;
  ssize_t wrote = process_vm_writev(self, &write_local, 1, &write_remote, 1, 0);
  if (wrote != (ssize_t)sizeof(expected)) return fail("self process_vm_writev size mismatch");
  if (memcmp(target_buf, expected, sizeof(expected)) != 0) {
    return fail("self process_vm_writev data mismatch");
  }

  // 4. Cross-process process_vm_readv across fork() (used by ikernel mach_vm_read).
  int pipe_ready[2] = {-1, -1};
  int pipe_done[2] = {-1, -1};
  if (pipe(pipe_ready) != 0 || pipe(pipe_done) != 0) return fail("pipe");

  char child_secret[64];
  snprintf(child_secret, sizeof(child_secret), "CHILD_VM_READV_MARKER_%ld", (long)self);
  pid_t child = fork();
  if (child < 0) return fail("fork");
  if (child == 0) {
    close(pipe_ready[0]);
    close(pipe_done[1]);
    // Modify in child so it is distinct from parent copy.
    memcpy(child_secret, "FORKED", 6);
    char b = 'R';
    if (write(pipe_ready[1], &b, 1) != 1) _exit(2);
    char d = 0;
    if (read(pipe_done[0], &d, 1) != 1) _exit(3);
    _exit(0);
  }
  close(pipe_ready[1]);
  close(pipe_done[0]);
  char ready = 0;
  if (read(pipe_ready[0], &ready, 1) != 1) return fail("read child ready");

  char observed[64] = {0};
  struct iovec cross_local = {observed, sizeof(observed)};
  struct iovec cross_remote = {child_secret, sizeof(child_secret)};
  errno = 0;
  ssize_t cross_got = process_vm_readv(child, &cross_local, 1, &cross_remote, 1, 0);
  char done = 'D';
  if (write(pipe_done[1], &done, 1) != 1) return fail("write child done");
  close(pipe_ready[0]);
  close(pipe_done[1]);
  int status = 0;
  waitpid(child, &status, 0);

  if (cross_got != (ssize_t)sizeof(observed)) return fail("cross-process process_vm_readv failed");
  if (memcmp(observed, "FORKED", 6) != 0) return fail("cross-process process_vm_readv data mismatch");

  printf("TRANSLATED_PROCESS_VM_RW_OK\n");
  return 0;
}
