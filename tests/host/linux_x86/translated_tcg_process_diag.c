// SPDX-License-Identifier: GPL-3.0-or-later
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

/* Original ARM64 instruction fixture. No firmware or external code is used. */
static int exercise(unsigned count) {
  size_t bytes = (size_t)count * 8;
  uint32_t *code = mmap(NULL, bytes, PROT_READ | PROT_WRITE,
                        MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (code == MAP_FAILED) return 1;
  uint64_t expected = 0, actual = 0;
  for (unsigned i = 0; i < count; ++i) {
    code[2 * i] = 0xd2800000u | ((i & 65535u) << 5); /* movz x0, imm16 */
    code[2 * i + 1] = 0xd65f03c0u;                 /* ret */
    expected += i & 65535u;
  }
  __builtin___clear_cache((char *)code, (char *)code + bytes);
  if (mprotect(code, bytes, PROT_READ | PROT_EXEC)) return 2;
  for (unsigned i = 0; i < count; ++i) {
    uint64_t (*function)(void) = (uint64_t (*)(void))(code + 2 * i);
    actual += function();
  }
  /* Keep this mapping so the child allocates fresh guest PCs. */
  return actual != expected;
}

int main(int argc, char **argv) {
  unsigned count = argc > 1 ? (unsigned)strtoul(argv[1], NULL, 10) : 600000;
  if (count == 0 || count > 1000000) return 3;
  if (exercise(count)) return 4;
  pid_t child = fork();
  if (child < 0) return 5;
  if (child == 0) _exit(exercise(12000));
  int status = 0;
  if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status)) return 6;
  printf("parent=%d child=%d\n", (int)getpid(), (int)child);
  return 0;
}
