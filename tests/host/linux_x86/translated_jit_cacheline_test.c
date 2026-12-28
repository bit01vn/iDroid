// SPDX-License-Identifier: GPL-3.0-or-later
// Original AArch64 cache-maintenance test for ikernel's 64-byte commpage contract.
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

typedef uint64_t (*GeneratedFunction)(void);

static void publish_code(uint8_t *write_view, uint8_t *execute_view, size_t length,
                         size_t data_stride, size_t instruction_stride) {
  for (size_t offset = 0; offset < length; offset += data_stride)
    __asm__ volatile("dc cvau, %0" : : "r"(write_view + offset) : "memory");
  __asm__ volatile("dsb ish" : : : "memory");
  for (size_t offset = 0; offset < length; offset += instruction_stride)
    __asm__ volatile("ic ivau, %0" : : "r"(execute_view + offset) : "memory");
  __asm__ volatile("dsb ish\nisb" : : : "memory");
}

int main(int argc, char **argv) {
  int use_remap = 0, use_runtime_stride = 0;
  for (int index = 1; index < argc; ++index) {
    if (!strcmp(argv[index], "--remap")) use_remap = 1;
    else if (!strcmp(argv[index], "--runtime-stride")) use_runtime_stride = 1;
    else return 2;
  }
  const size_t bytes = 4096, functions = 16, spacing = 16;
  int descriptor = -1;
  uint8_t *write_view = MAP_FAILED, *execute_view = MAP_FAILED;
  if (use_remap) {
    write_view = mmap(NULL, bytes, PROT_READ | PROT_WRITE,
                      MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    if (write_view != MAP_FAILED)
      execute_view = mremap(write_view, 0, bytes, MREMAP_MAYMOVE);
    if (execute_view != MAP_FAILED && mprotect(execute_view, bytes, PROT_READ | PROT_EXEC)) {
      munmap(execute_view, bytes);
      execute_view = MAP_FAILED;
    }
  } else {
    descriptor = memfd_create("original-jit-cacheline", 0);
    if (descriptor >= 0 && !ftruncate(descriptor, (off_t)bytes)) {
      write_view = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, descriptor, 0);
      execute_view = mmap(NULL, bytes, PROT_READ | PROT_EXEC, MAP_SHARED, descriptor, 0);
    }
  }
  int status = 1;
  if (write_view == MAP_FAILED || execute_view == MAP_FAILED) {
    perror("JIT alias setup");
    goto done;
  }
  uint64_t cache_type;
  __asm__ volatile("mrs %0, ctr_el0" : "=r"(cache_type));
  const size_t runtime_instruction = 4u << (cache_type & 15);
  const size_t runtime_data = 4u << ((cache_type >> 16) & 15);
  const size_t instruction_stride = use_runtime_stride ? runtime_instruction : 64;
  const size_t data_stride = use_runtime_stride ? runtime_data : 64;
  for (unsigned round = 1; round <= 32; ++round) {
    for (unsigned index = 0; index < functions; ++index) {
      uint32_t code[] = {0xd2800000u | ((round * 32u + index) << 5), 0xd65f03c0u};
      memcpy(write_view + index * spacing, code, sizeof code);
    }
    publish_code(write_view, execute_view, functions * spacing, data_stride, instruction_stride);
    for (unsigned index = 0; index < functions; ++index) {
      GeneratedFunction function = (GeneratedFunction)(uintptr_t)(execute_view + index * spacing);
      uint64_t actual = function(), expected = round * 32u + index;
      if (actual != expected) {
        fprintf(stderr, "JIT_CACHELINE_STALE mode=%s stride=%zu I=%zu D=%zu round=%u offset=%zu expected=%llu actual=%llu\n",
                use_remap ? "remap" : "file", instruction_stride, runtime_instruction, runtime_data,
                round, index * spacing, (unsigned long long)expected, (unsigned long long)actual);
        goto done;
      }
    }
  }
  if (!use_runtime_stride && (runtime_instruction != 64 || runtime_data != 64)) {
    fprintf(stderr, "JIT cache geometry differs from the selected 64-byte contract\n");
    goto done;
  }
  printf("JIT_CACHELINE_OK mode=%s stride=%zu I=%zu D=%zu\n",
         use_remap ? "remap" : "file", instruction_stride, runtime_instruction, runtime_data);
  status = 0;
done:
  if (execute_view != MAP_FAILED) munmap(execute_view, bytes);
  if (write_view != MAP_FAILED) munmap(write_view, bytes);
  if (descriptor >= 0) close(descriptor);
  return status;
}
