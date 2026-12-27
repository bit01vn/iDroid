// SPDX-License-Identifier: GPL-3.0-or-later

#define _GNU_SOURCE
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <pthread.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <ucontext.h>
#include <unistd.h>

#define GUEST_CODE_ADDRESS UINT64_C(0x100000000)
#define GUEST_CODE_LIMIT UINT64_C(0x1800000000)
#define DARWIN_SYSCALL_NUMBER 20
#define DARWIN_TEST_RESULT 42
#ifndef PR_SYS_DISPATCH_INCLUSIVE_ON
#define PR_SYS_DISPATCH_INCLUSIVE_ON 2
#endif

static _Thread_local volatile sig_atomic_t trap_count;
static _Thread_local volatile sig_atomic_t context_matches;

struct trap_check {
  uint32_t *guest_code;
  uint32_t *linux_code;
  int translated;
  int passed;
};

static void handle_guest_trap(int signal_number, siginfo_t *information, void *context) {
  ucontext_t *frame = context;
  ++trap_count;
  context_matches = signal_number == SIGSYS && information->si_signo == SIGSYS &&
                    frame->uc_mcontext.pc == GUEST_CODE_ADDRESS + 12 &&
                    frame->uc_mcontext.regs[16] == DARWIN_SYSCALL_NUMBER &&
                    frame->uc_mcontext.regs[8] == SYS_getpid;
  frame->uc_mcontext.regs[0] = DARWIN_TEST_RESULT;
}

static int install_native_trap(void) {
  struct sock_filter instructions[] = {
      BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, instruction_pointer) + 4),
      BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, GUEST_CODE_ADDRESS >> 32, 0, 2),
      BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, GUEST_CODE_LIMIT >> 32, 1, 0),
      BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_TRAP),
      BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
  };
  struct sock_fprog program = {sizeof(instructions) / sizeof(instructions[0]), instructions};
  if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0) {
    perror("PR_SET_NO_NEW_PRIVS");
    return 1;
  }
  if (syscall(SYS_seccomp, SECCOMP_SET_MODE_FILTER, SECCOMP_FILTER_FLAG_TSYNC, &program) != 0) {
    perror("seccomp(SECCOMP_FILTER_FLAG_TSYNC)");
    return 1;
  }
  return 0;
}

static uint32_t *map_test_code(uintptr_t address, size_t mapping_size) {
  uint32_t *code = mmap((void *)address, mapping_size, PROT_READ | PROT_WRITE,
                        MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
  if (code == MAP_FAILED) {
    perror("map test instructions");
    return NULL;
  }
  if ((uintptr_t)code != address) {
    fprintf(stderr, "translator did not honor the fixed test address\n");
    return NULL;
  }
  return code;
}

static int verify_trap(const char *execution_context, const struct trap_check *check) {
  if (check->translated &&
      prctl(PR_SET_SYSCALL_USER_DISPATCH, PR_SYS_DISPATCH_INCLUSIVE_ON,
            (unsigned long)GUEST_CODE_ADDRESS,
            (unsigned long)(GUEST_CODE_LIMIT - GUEST_CODE_ADDRESS), 0UL) != 0) {
    perror("prctl(PR_SYS_DISPATCH_INCLUSIVE_ON)");
    return 0;
  }
  trap_count = 0;
  context_matches = 0;
  long linux_pid_before = syscall(SYS_getpid);
  long darwin_result = ((long (*)(void))check->guest_code)();
  long linux_pid_above = ((long (*)(void))check->linux_code)();
  long linux_pid_after = syscall(SYS_getpid);
  int linux_syscall_works =
      linux_pid_before > 0 && linux_pid_before == linux_pid_above && linux_pid_before == linux_pid_after;
  int passed = trap_count == 1 && context_matches && darwin_result == DARWIN_TEST_RESULT &&
               linux_syscall_works;
  printf("%s: %s Darwin SIGSYS count=%d context=%d result=%ld; Linux getpid=%s\n",
         passed ? "PASS" : "FAIL", execution_context, (int)trap_count, (int)context_matches,
         darwin_result, linux_syscall_works ? "ok" : "failed");
  return passed;
}

static void *verify_thread_trap(void *argument) {
  struct trap_check *check = argument;
  check->passed = verify_trap("new thread", check);
  return NULL;
}

int main(int argument_count, char **arguments) {
  int native = argument_count == 2 && strcmp(arguments[1], "--native") == 0;
  int translated = argument_count == 2 && strcmp(arguments[1], "--translated") == 0;
  if (!native && !translated) {
    fprintf(stderr, "usage: %s --native|--translated\n", arguments[0]);
    return 2;
  }

  const size_t mapping_size = 16384;
  uint32_t *guest_code = map_test_code(GUEST_CODE_ADDRESS, mapping_size);
  uint32_t *linux_code = map_test_code(GUEST_CODE_LIMIT, mapping_size);
  if (!guest_code || !linux_code) return 1;
  guest_code[0] = 0xd2800010 | (DARWIN_SYSCALL_NUMBER << 5);  // mov x16, #Darwin getpid
  guest_code[1] = 0xd2800008 | (SYS_getpid << 5);            // mov x8, #Linux getpid
  guest_code[2] = 0xd4001001;                               // svc #0x80
  guest_code[3] = 0xd65f03c0;                               // ret
  linux_code[0] = 0xd2800008 | (SYS_getpid << 5);            // mov x8, #Linux getpid
  linux_code[1] = 0xd4000001;                               // svc #0
  linux_code[2] = 0xd65f03c0;                               // ret
  __builtin___clear_cache((char *)guest_code, (char *)(guest_code + 4));
  __builtin___clear_cache((char *)linux_code, (char *)(linux_code + 3));
  if (mprotect(guest_code, mapping_size, PROT_READ | PROT_EXEC) != 0 ||
      mprotect(linux_code, mapping_size, PROT_READ | PROT_EXEC) != 0) {
    perror("make test instructions executable");
    return 1;
  }

  struct sigaction action = {.sa_sigaction = handle_guest_trap, .sa_flags = SA_SIGINFO};
  sigemptyset(&action.sa_mask);
  if (sigaction(SIGSYS, &action, NULL) != 0) {
    perror("register SIGSYS handler");
    return 1;
  }
  if (native && install_native_trap() != 0) return 1;

  struct trap_check check = {.guest_code = guest_code, .linux_code = linux_code,
                             .translated = translated};
  if (!verify_trap("initial thread", &check)) return 1;
  pthread_t thread;
  int error = pthread_create(&thread, NULL, verify_thread_trap, &check);
  if (error != 0) {
    fprintf(stderr, "pthread_create: %s\n", strerror(error));
    return 1;
  }
  error = pthread_join(thread, NULL);
  if (error != 0) {
    fprintf(stderr, "pthread_join: %s\n", strerror(error));
    return 1;
  }
  if (!check.passed) return 1;

  fflush(stdout);
  pid_t child = fork();
  if (child < 0) {
    perror("fork");
    return 1;
  }
  if (child == 0) {
    int passed = verify_trap("forked child", &check);
    fflush(stdout);
    _exit(passed ? 0 : 1);
  }
  int status;
  if (waitpid(child, &status, 0) != child) {
    perror("waitpid");
    return 1;
  }
  return WIFEXITED(status) && WEXITSTATUS(status) == 0 ? 0 : 1;
}
