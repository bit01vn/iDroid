// SPDX-License-Identifier: GPL-3.0-or-later
#include <stdint.h>
#include <pthread.h>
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

typedef struct {
  unsigned count;
  int result;
} Work;

static void *run_exercise(void *argument) {
  Work *work = argument;
  work->result = exercise(work->count);
  return NULL;
}

int main(int argc, char **argv) {
  unsigned count = argc > 1 ? (unsigned)strtoul(argv[1], NULL, 10) : 600000;
  unsigned child_count = argc > 2 ? (unsigned)strtoul(argv[2], NULL, 10) : 12000;
  unsigned parallel_count = argc > 3 ? (unsigned)strtoul(argv[3], NULL, 10) : 0;
  if (count == 0 || count > 1000000) return 3;
  if (exercise(count)) return 4;
  if (parallel_count) {
    pthread_t threads[2];
    Work work[2] = {{parallel_count, 0}, {parallel_count, 0}};
    if (pthread_create(&threads[0], NULL, run_exercise, &work[0]) ||
        pthread_create(&threads[1], NULL, run_exercise, &work[1])) return 7;
    if (pthread_join(threads[0], NULL) || pthread_join(threads[1], NULL) ||
        work[0].result || work[1].result) return 8;
  }
  pid_t child = fork();
  if (child < 0) return 5;
  if (child == 0) _exit(exercise(child_count));
  int status = 0;
  if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status)) return 6;
  printf("parent=%d child=%d\n", (int)getpid(), (int)child);
  return 0;
}
