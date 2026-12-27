// SPDX-License-Identifier: GPL-3.0-or-later

#define _GNU_SOURCE
#include <errno.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>

enum { child_result = 42, stack_size = 128 * 1024 };

static int write_result(void *argument) {
  *(volatile int *)argument = child_result;
  return 0;
}

int main(int argc, char **argv) {
  int with_sigchld = argc == 2 && strcmp(argv[1], "--sigchld") == 0;
  if (argc != 1 && !with_sigchld) {
    fprintf(stderr, "usage: %s [--sigchld]\n", argv[0]);
    return 2;
  }
  // Mirror validate_exec_image() in kernel/proc.cpp. An ordinary fork succeeds
  // but loses the result, because this request lives on the parent's stack.
  volatile int result = 0;
  char *stack = mmap(NULL, stack_size, PROT_READ | PROT_WRITE,
                     MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (stack == MAP_FAILED) {
    perror("map clone stack");
    return 1;
  }
  int child = clone(write_result, stack + stack_size,
                    CLONE_VM | CLONE_VFORK | (with_sigchld ? SIGCHLD : 0), (void *)&result);
  if (child < 0) {
    perror(with_sigchld ? "clone(CLONE_VM | CLONE_VFORK | SIGCHLD)" :
                         "clone(CLONE_VM | CLONE_VFORK)");
    munmap(stack, stack_size);
    return 1;
  }
  int status;
  int waited;
  do {
    waited = waitpid(child, &status, with_sigchld ? 0 : __WCLONE);
  } while (waited < 0 && errno == EINTR);
  if (waited != child) {
    perror(with_sigchld ? "waitpid(SIGCHLD child)" : "waitpid(__WCLONE)");
    return 1;
  }
  int passed = WIFEXITED(status) && WEXITSTATUS(status) == 0 && result == child_result;
  printf("%s: CLONE_VM | CLONE_VFORK%s shared request result=%d\n",
         passed ? "PASS" : "FAIL", with_sigchld ? " | SIGCHLD" : "", result);
  munmap(stack, stack_size);
  return passed ? 0 : 1;
}
