// SPDX-License-Identifier: GPL-3.0-or-later
// Original ARM64 indirect-dispatch and translated-code invalidation checks.
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

typedef uint64_t (*GeneratedFunction)(void);

static uint32_t return_value(unsigned value) {
  return 0xd2800000u | ((value & 65535u) << 5);  // movz x0, #value
}

static void fill_code(uint32_t *code, unsigned count, unsigned add) {
  for (unsigned i = 0; i < count; ++i) {
    code[i * 4] = return_value(i + add);
    code[i * 4 + 1] = 0xd65f03c0u;  // ret
    code[i * 4 + 2] = 0xd503201fu;  // nop
    code[i * 4 + 3] = 0xd503201fu;
  }
}

static void flush_code(uint32_t *code, size_t bytes) {
  __builtin___clear_cache((char *)code, (char *)code + bytes);
}

static int verify_functions(GeneratedFunction *functions, unsigned count, unsigned add) {
  for (unsigned i = 0; i < count; ++i) {
    if (functions[i]() != i + add) {
      fprintf(stderr, "indirect target %u returned stale/incorrect code\n", i);
      return 1;
    }
  }
  return 0;
}

static double now_ms(void) {
  struct timespec now;
  if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) {
    perror("clock_gettime");
    exit(1);
  }
  return now.tv_sec * 1000. + now.tv_nsec / 1e6;
}

static int check_size(unsigned count, int benchmark) {
  size_t bytes = count * 16u;
  uint32_t *code = mmap(NULL, bytes, PROT_READ | PROT_WRITE,
                        MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  GeneratedFunction *functions = calloc(count, sizeof(*functions));
  if (code == MAP_FAILED || !functions) return 1;
  fill_code(code, count, 0);
  flush_code(code, bytes);
  if (mprotect(code, bytes, PROT_READ | PROT_EXEC) != 0) return 1;
  for (unsigned i = 0; i < count; ++i)
    functions[i] = (GeneratedFunction)(uintptr_t)(code + i * 4);
  double start = now_ms();
  if (verify_functions(functions, count, 0)) return 1;
  double cold_ms = now_ms() - start;

  if (benchmark) {
    for (unsigned pass = 0; pass < 5; ++pass) {
      uint64_t checksum = 0, expected = 0;
      unsigned index = 0;
      start = now_ms();
      for (unsigned iteration = 0; iteration < 1000000; ++iteration) {
        index = (index * 1664525u + 1013904223u) & (count - 1);
        checksum += functions[index]();
        expected += index;
      }
      double elapsed = now_ms() - start;
      if (checksum != expected) return 1;
      printf("{\"targets\":%u,\"pass\":%u,\"cold_ms\":%.3f,\"warm_ms\":%.3f,\"checksum\":%llu}\n",
             count, pass, cold_ms, elapsed, (unsigned long long)checksum);
    }
  }

  // Refill the jump cache after making the page writable, then change code
  // without another protection syscall: the translator must notice the store.
  if (mprotect(code, bytes, PROT_READ | PROT_WRITE | PROT_EXEC) != 0) return 1;
  unsigned selected = count / 2;
  if (functions[selected]() != selected) return 1;
  code[selected * 4] = return_value(selected + 7);
  flush_code(code + selected * 4, 4);
  if (functions[selected]() != selected + 7) {
    fputs("stale jump-cache entry after self-modifying code\n", stderr);
    return 1;
  }

  // Private code changes and invalidation in a fork child must not alter its parent.
  pid_t child = fork();
  if (child < 0) return 1;
  if (child == 0) {
    code[selected * 4] = return_value(selected + 11);
    flush_code(code + selected * 4, 4);
    _exit(functions[selected]() == selected + 11 ? 0 : 1);
  }
  int status;
  if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status) != 0)
    return 1;
  if (functions[selected]() != selected + 7) return 1;

  void *replacement = mmap(code, bytes, PROT_READ | PROT_WRITE,
                           MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED, -1, 0);
  if (replacement != code) return 1;
  fill_code(code, count, 1);
  flush_code(code, bytes);
  if (mprotect(code, bytes, PROT_READ | PROT_EXEC) != 0) return 1;
  if (verify_functions(functions, count, 1)) return 1;
  free(functions);
  return munmap(code, bytes) != 0;
}

int main(int argc, char **argv) {
  if (argc > 2 || (argc == 2 && strcmp(argv[1], "--benchmark") != 0)) return 2;
  const unsigned counts[] = {64, 1024, 4096, 16384};
  for (unsigned i = 0; i < sizeof(counts) / sizeof(counts[0]); ++i)
    if (check_size(counts[i], argc == 2)) return 1;
  if (argc == 1) puts("TRANSLATED_INDIRECT_DISPATCH_OK");
  return 0;
}
