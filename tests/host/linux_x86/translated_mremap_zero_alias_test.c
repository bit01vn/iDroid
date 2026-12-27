// SPDX-License-Identifier: GPL-3.0-or-later
// Regression test for Linux mremap(old_addr, 0, new_size, MREMAP_MAYMOVE|MREMAP_FIXED, new_addr)
// under qemu-aarch64. ikernel's vm::share_at uses old_size=0 to alias MAP_SHARED pages for
// mach_vm_remap(..., copy=FALSE), which SwiftUI's AttributeGraph requires when growing its table.
#define _GNU_SOURCE
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <unistd.h>

int main(void) {
  const size_t len = 16384;
  int fd = (int)syscall(SYS_memfd_create, "idroid-mremap-alias", 1 /*MFD_CLOEXEC*/);
  if (fd < 0) {
    perror("memfd_create");
    return 1;
  }
  if (ftruncate(fd, (off_t)len) != 0) {
    perror("ftruncate");
    return 1;
  }
  volatile uint32_t* src = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  if (src == MAP_FAILED) {
    perror("mmap src");
    return 1;
  }
  volatile uint32_t* dst = mmap(NULL, len, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (dst == MAP_FAILED) {
    perror("mmap dst");
    return 1;
  }
  close(fd);

  src[0] = 0x11223344u;
  src[len / sizeof(uint32_t) - 1] = 0xAABBCCDDu;

  void* mapped = mremap((void*)src, 0, len, MREMAP_MAYMOVE | MREMAP_FIXED, (void*)dst);
  if (mapped == MAP_FAILED) {
    fprintf(stderr, "MREMAP_ZERO_ALIAS_FAILED errno=%d\n", errno);
    return 2;
  }
  if (mapped != (void*)dst) {
    fprintf(stderr, "MREMAP_ZERO_ALIAS_WRONG_ADDR got=%p want=%p\n", mapped, (void*)dst);
    return 3;
  }
  if (dst[0] != 0x11223344u || dst[len / sizeof(uint32_t) - 1] != 0xAABBCCDDu) {
    fprintf(stderr, "MREMAP_ZERO_ALIAS_CONTENT_MISMATCH\n");
    return 4;
  }
  // Writing through the alias must be visible through the original mapping.
  dst[0] = 0x55667788u;
  if (src[0] != 0x55667788u) {
    fprintf(stderr, "MREMAP_ZERO_ALIAS_NOT_SHARED src[0]=%#x\n", src[0]);
    return 5;
  }
  // Original mapping must still be writable and visible through the alias.
  src[1] = 0xCAFEBABEu;
  if (dst[1] != 0xCAFEBABEu) {
    fprintf(stderr, "MREMAP_ZERO_ALIAS_REVERSE_NOT_SHARED dst[1]=%#x\n", dst[1]);
    return 6;
  }
  puts("TRANSLATED_MREMAP_ZERO_ALIAS_OK");
  return 0;
}
