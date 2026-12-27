// SPDX-License-Identifier: GPL-3.0-or-later

#include "exec_validation_service.h"

#include <atomic>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

using idroid::ExecValidationProtocol;
using idroid::ExecValidationService;

namespace {
std::atomic<int> failures{0};
volatile sig_atomic_t child_signals = 0;
char file_path[4096];
struct InspectionFixture {
  char path[4096];
  char header[6];
};

void check(bool condition, const char* description) {
  if (!condition) { fprintf(stderr, "FAIL: %s (errno %d)\n", description, errno); ++failures; }
}

void signal_child(int) { child_signals = child_signals + 1; }

bool inspect_file() {
  ExecValidationProtocol::Response response{};
  int error = ExecValidationService::inspect(file_path, &response);
  return !error && !response.error && response.size == 6 && !memcmp(response.header, "IMAGE\n", 6);
}

bool inspect_fixture(const InspectionFixture& fixture) {
  ExecValidationProtocol::Response response{};
  int error = ExecValidationService::inspect(fixture.path, &response);
  return !error && !response.error && response.size == sizeof fixture.header &&
         !memcmp(response.header, fixture.header, sizeof fixture.header);
}

void* inspect_repeatedly(void* argument) {
  auto& fixture = *static_cast<InspectionFixture*>(argument);
  for (int index = 0; index < 16; ++index) check(inspect_fixture(fixture), "concurrent request owns its distinct reply");
  return nullptr;
}

int request_malformed(int control, int identity, bool closed_reply) {
  int replies[2];
  if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, replies)) return errno;
  ExecValidationProtocol::Request request{};
  request.version = 0;
  iovec data{&request, sizeof request};
  alignas(cmsghdr) char ancillary[CMSG_SPACE(2 * sizeof(int))]{};
  msghdr message{};
  message.msg_iov = &data;
  message.msg_iovlen = 1;
  message.msg_control = ancillary;
  message.msg_controllen = sizeof ancillary;
  cmsghdr* rights = CMSG_FIRSTHDR(&message);
  rights->cmsg_level = SOL_SOCKET;
  rights->cmsg_type = SCM_RIGHTS;
  rights->cmsg_len = CMSG_LEN(2 * sizeof(int));
  int descriptors[] = {identity, replies[1]};
  memcpy(CMSG_DATA(rights), descriptors, sizeof descriptors);
  if (closed_reply) { close(replies[0]); replies[0] = -1; }
  ssize_t sent = sendmsg(control, &message, MSG_NOSIGNAL);
  close(replies[1]);
  int error = sent < 0 ? errno : 0;
  if (!error && !closed_reply) {
    timeval timeout{2, 0};
    setsockopt(replies[0], SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout);
    ExecValidationProtocol::Response response{};
    ssize_t received = recv(replies[0], &response, sizeof response, 0);
    if (received != sizeof response || response.error != EPROTO) error = EIO;
  }
  if (replies[0] >= 0) close(replies[0]);
  return error;
}
}  // namespace

int main(int argc, char** argv) {
  if (argc < 2 || argc > 3) return 2;
  const char* mode = argc == 3 ? argv[2] : "--complete";
  check(!ExecValidationService::enabled(), "service disabled by default");
  check(ExecValidationService::start("relative-helper", 2000) == EINVAL, "absolute helper path required");
  check(prctl(PR_SET_CHILD_SUBREAPER, 1) == 0, "set test subreaper");
  check(ExecValidationService::start(argv[1], 2000) == ENOTSUP, "already-subreaper startup refused");
  check(prctl(PR_SET_CHILD_SUBREAPER, 0) == 0, "reset test subreaper");
  int error = ExecValidationService::start(argv[1], 2000);
  if (!strcmp(mode, "--bad-start")) {
    check(error != 0 && !ExecValidationService::enabled(), "bad helper rejected before activation");
    return failures ? 1 : 0;
  }
  check(error == 0, "start separately executed service");
  if (error) { fprintf(stderr, "start errno=%d\n", error); return 1; }
  char directory[] = "/tmp/idroid-exec-service-XXXXXX";
  if (!mkdtemp(directory)) return 1;
  snprintf(file_path, sizeof file_path, "%s/image", directory);
  int file = open(file_path, O_CREAT | O_RDWR | O_CLOEXEC, 0755);
  check(file >= 0 && write(file, "IMAGE\n", 6) == 6, "prepare executable fixture");
  ExecValidationProtocol::Response response{};
  error = ExecValidationService::inspect(file_path, &response);
  if (!strcmp(mode, "--bad-reply")) {
    check(error == EPROTO || error == EPIPE || error == ECONNRESET, "malformed/closed reply fails closed");
    close(file); unlink(file_path); rmdir(directory);
    return failures ? 1 : 0;
  }
  check(!error && !response.error && inspect_file(), "actual service reads executable header");
  pid_t service = response.process;
  check(service > 0 && service == response.session && response.session != getsid(0), "helper isolated session");
  errno = 0;
  check(waitpid(service, nullptr, WNOHANG) == -1 && errno == ECHILD, "helper never a guest host child");
  int control = -1;
  for (int descriptor = 2000; descriptor < 2100; ++descriptor)
    if (ExecValidationService::is_descriptor(descriptor)) control = descriptor;
  check(control >= 2000 && (fcntl(control, F_GETFD) & FD_CLOEXEC), "private control descriptor is CLOEXEC");
  check(ExecValidationService::start(argv[1], 2000) == EALREADY, "service selection immutable");
  if (!strcmp(mode, "--lifetime") || !strcmp(mode, "--orphan")) {
    printf("SERVICE_PID=%d\n", service);
    fflush(stdout);
    if (!strcmp(mode, "--orphan")) {
      pid_t client = fork();
      if (client < 0) return 1;
      if (!client) {
        usleep(200000);
        bool passed = inspect_file();
        printf("%s: inherited client survives creator exit\n", passed ? "PASS" : "FAIL");
        fflush(stdout);
        close(file); unlink(file_path); rmdir(directory);
        _exit(passed ? 0 : 1);
      }
    } else { close(file); unlink(file_path); rmdir(directory); }
    return failures ? 1 : 0;
  }
  struct sigaction action{};
  action.sa_handler = signal_child;
  sigemptyset(&action.sa_mask);
  sigaction(SIGCHLD, &action, nullptr);
  int input_flags = fcntl(0, F_GETFD);
  struct flock lock{};
  lock.l_type = F_WRLCK;
  lock.l_whence = SEEK_SET;
  check(fcntl(file, F_SETLK, &lock) == 0 && inspect_file(), "inspect while caller owns POSIX lock");
  pid_t contender = fork();
  if (!contender) {
    bool held = fcntl(file, F_SETLK, &lock) < 0 && (errno == EAGAIN || errno == EACCES);
    _exit(held ? 0 : 1);
  }
  int status = 0;
  pid_t waited = -1;
  if (contender > 0) do waited = waitpid(contender, &status, 0); while (waited < 0 && errno == EINTR);
  check(waited == contender && contender > 0 && WIFEXITED(status) && !WEXITSTATUS(status),
        "closing O_PATH pin preserves caller record locks");
  check(fcntl(0, F_GETFD) == input_flags, "stdin remains unchanged");
  char caller_descriptor[64];
  snprintf(caller_descriptor, sizeof caller_descriptor, "/proc/self/fd/%d", file);
  check(!ExecValidationService::inspect(caller_descriptor, &response) && !response.error &&
        response.size == 6, "caller-relative proc fd pins caller inode");
  chmod(file_path, 0644);
  check(ExecValidationService::inspect(file_path, &response) == EACCES, "pinned caller X_OK checked");
  chmod(file_path, 0755);
  check(ExecValidationService::inspect("/definitely/missing/idroid", &response) == ENOENT, "missing path errno");
  check(!ExecValidationService::inspect(directory, &response) && response.error == EACCES, "directory rejected");
  char fifo[4096];
  snprintf(fifo, sizeof fifo, "%s/fifo", directory);
  check(mkfifo(fifo, 0755) == 0, "prepare FIFO");
  check(!ExecValidationService::inspect(fifo, &response) && response.error == EACCES, "FIFO rejected without blocking");
  unlink(fifo);
  check(!request_malformed(control, file, false), "malformed request rejected");
  check(!request_malformed(control, file, true) && inspect_file(), "abandoned reply cannot stall service");
  InspectionFixture fixtures[8]{};
  for (unsigned index = 0; index < 8; ++index) {
    snprintf(fixtures[index].path, sizeof fixtures[index].path, "%s/client-%u", directory, index);
    memset(fixtures[index].header, 'A' + index, sizeof fixtures[index].header);
    int descriptor = open(fixtures[index].path, O_CREAT | O_WRONLY | O_CLOEXEC, 0755);
    check(descriptor >= 0 && write(descriptor, fixtures[index].header, sizeof fixtures[index].header) ==
          sizeof fixtures[index].header, "prepare distinct client content");
    if (descriptor >= 0) close(descriptor);
  }
  pthread_t threads[4]{};
  bool started[4]{};
  for (unsigned index = 0; index < 4; ++index) {
    started[index] = !pthread_create(&threads[index], nullptr, inspect_repeatedly, &fixtures[index]);
    check(started[index], "start concurrent client");
  }
  pid_t children[4];
  for (unsigned number = 0; number < 4; ++number) {
    auto& child = children[number];
    child = fork();
    if (!child) {
      for (int index = 0; index < 16; ++index) if (!inspect_fixture(fixtures[number + 4])) _exit(1);
      _exit(0);
    }
    check(child > 0, "fork concurrent client");
  }
  for (unsigned index = 0; index < 4; ++index)
    if (started[index]) check(!pthread_join(threads[index], nullptr), "join concurrent client");
  for (auto child : children) {
    if (child <= 0) continue;
    do waited = waitpid(child, &status, 0); while (waited < 0 && errno == EINTR);
    check(waited == child && WIFEXITED(status) && !WEXITSTATUS(status), "forked requests preserve distinct reply ownership");
  }
  for (const auto& fixture : fixtures) unlink(fixture.path);
  rlimit original{};
  getrlimit(RLIMIT_NOFILE, &original);
  rlimit restricted = original;
  restricted.rlim_cur = 64;
  bool limited = !setrlimit(RLIMIT_NOFILE, &restricted);
  check(limited, "restrict client descriptor limit");
  if (limited)
    check(ExecValidationService::inspect(file_path, &response) == EMFILE,
          "unavailable private range returns EMFILE while low slots remain free");
  int occupied[64];
  unsigned used = 0;
  while (limited && used < 64) {
    int descriptor = open("/dev/null", O_RDONLY | O_CLOEXEC);
    if (descriptor < 0) break;
    occupied[used++] = descriptor;
  }
  if (limited)
    check(ExecValidationService::inspect(file_path, &response) == EMFILE, "transport exhaustion fails closed with EMFILE");
  for (unsigned index = 0; index < used; ++index) close(occupied[index]);
  check(!setrlimit(RLIMIT_NOFILE, &original) && inspect_file(), "service survives descriptor exhaustion");
  child_signals = 0;
  check(!kill(service, SIGKILL), "stop isolated helper");
  usleep(100000);
  check(child_signals == 0, "helper death cannot produce guest host SIGCHLD");
  error = ExecValidationService::inspect(file_path, &response);
  check(error == EPIPE || error == ECONNRESET, "dead helper fails closed");
  close(file); unlink(file_path); rmdir(directory);
  printf("%s: actual exec validation service, locks, errno, threads/forks, IPC and lifecycle\n",
         failures ? "FAIL" : "PASS");
  return failures ? 1 : 0;
}
