// SPDX-License-Identifier: GPL-3.0-or-later

#include "exec_validation_service.h"

#include <cerrno>
#include <climits>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/resource.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

namespace idroid {
namespace {
using Protocol = ExecValidationProtocol;

int receive_response(int descriptor, Protocol::Response* response) {
  timespec started{};
  if (clock_gettime(CLOCK_MONOTONIC, &started)) return errno;
  for (;;) {
    timespec now{};
    if (clock_gettime(CLOCK_MONOTONIC, &now)) return errno;
    int64_t elapsed = (now.tv_sec - started.tv_sec) * 1000 +
                      (now.tv_nsec - started.tv_nsec) / 1000000;
    if (elapsed >= Protocol::kTimeoutMilliseconds) return ETIMEDOUT;
    pollfd pending{descriptor, POLLIN, 0};
    int result = poll(&pending, 1, Protocol::kTimeoutMilliseconds - static_cast<int>(elapsed));
    if (result < 0) { if (errno == EINTR) continue; return errno; }
    if (!result) return ETIMEDOUT;
    ssize_t size = recv(descriptor, response, sizeof *response, MSG_TRUNC | MSG_DONTWAIT);
    if (size < 0) { if (errno == EINTR || errno == EAGAIN) continue; return errno; }
    if (!size) return EPIPE;
    if (size != sizeof *response || response->magic != Protocol::kMagic ||
        response->version != Protocol::kVersion || response->size > Protocol::kHeaderSize ||
        response->error < 0 || response->error > 4095 ||
        (response->error && response->size)) return EPROTO;
    return 0;
  }
}
}  // namespace

int ExecValidationService::descriptor_ = -1;
int ExecValidationService::private_minimum_ = 0;

bool ExecValidationService::enabled() { return descriptor_ >= 0; }
bool ExecValidationService::is_descriptor(int descriptor) {
  return descriptor >= 0 && descriptor == descriptor_;
}

int ExecValidationService::start(const char* executable, int private_minimum) {
  if (enabled()) return EALREADY;
  if (!executable || executable[0] != '/' || private_minimum < 4) return EINVAL;
  int subreaper = 0;
  if (prctl(PR_GET_CHILD_SUBREAPER, &subreaper)) return errno;
  if (subreaper) return ENOTSUP;
  int endpoints[2];
  if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, endpoints)) return errno;
  int control = fcntl(endpoints[0], F_DUPFD_CLOEXEC, private_minimum);
  int error = errno;
  if (control < 0 && error == EINVAL) error = EMFILE;
  close(endpoints[0]);
  if (control < 0) { close(endpoints[1]); return error; }
  rlimit limit{};
  if (getrlimit(RLIMIT_NOFILE, &limit)) {
    error = errno; close(control); close(endpoints[1]); return error;
  }
  // Only the intermediate child is ours. Its service child is adopted outside
  // the guest tree before ikernel becomes a subreaper. There is no guest-visible
  // helper exit, and the service lives until every inherited control end closes.
  pid_t intermediate = fork();
  error = errno;
  if (intermediate == 0) {
    pid_t service = fork();
    if (service < 0) _exit(125);
    if (service > 0) _exit(0);
    if (setsid() < 0) _exit(125);
    if (dup2(endpoints[1], Protocol::kServiceDescriptor) < 0 ||
        fcntl(Protocol::kServiceDescriptor, F_SETFD, 0) < 0) _exit(125);
#ifdef SYS_close_range
    if (syscall(SYS_close_range, 4U, ~0U, 0U) != 0)
#endif
      for (rlim_t descriptor = 4; descriptor < limit.rlim_cur && descriptor < INT_MAX; ++descriptor)
        close(static_cast<int>(descriptor));
    close(0); close(1); close(2);
    char* const arguments[] = {const_cast<char*>(executable), const_cast<char*>("--serve"), nullptr};
    char* const environment[] = {nullptr};
    execve(executable, arguments, environment);
    _exit(127);
  }
  close(endpoints[1]);
  if (intermediate < 0) { close(control); return error; }
  int status = 0;
  pid_t waited;
  do waited = waitpid(intermediate, &status, 0); while (waited < 0 && errno == EINTR);
  if (waited != intermediate || !WIFEXITED(status) || WEXITSTATUS(status)) {
    error = waited < 0 ? errno : EIO; close(control); return error;
  }
  Protocol::Response ready{};
  error = receive_response(control, &ready);
  if (!error && (ready.error || ready.size || ready.process <= 0 || ready.session != ready.process))
    error = EPROTO;
  if (!error) {
    int flags = fcntl(control, F_GETFL);
    if (flags < 0 || fcntl(control, F_SETFL, flags | O_NONBLOCK)) error = errno;
  }
  if (error) { close(control); return error; }
  private_minimum_ = private_minimum;
  descriptor_ = control;
  return 0;
}

int ExecValidationService::inspect(const char* host_path, Protocol::Response* response) {
  if (!enabled()) return ENOTCONN;
  if (!host_path || !response) return EINVAL;
  // O_PATH pins the caller's file identity without opening it for I/O. Closing
  // an O_PATH fd does not release the caller's POSIX record locks (regression
  // tested). In particular, /dev/fd and /proc/self are resolved in this caller.
  auto make_private = [](int descriptor) {
    int moved = fcntl(descriptor, F_DUPFD_CLOEXEC, private_minimum_);
    int error = errno;
    // The command and minimum were established at startup. Linux reports
    // EINVAL when a later lowered fd limit removes that entire private range.
    if (moved < 0 && error == EINVAL) error = EMFILE;
    close(descriptor);
    errno = error;
    return moved;
  };
  int opened = open(host_path, O_PATH | O_CLOEXEC);
  if (opened < 0) return errno;
  int identity = make_private(opened);
  if (identity < 0) return errno;
  int error = 0;
  // The helper inherits host credentials at startup. Check readable access in
  // this caller's current effective context before it opens the pinned inode.
#ifdef SYS_faccessat2
  if (syscall(SYS_faccessat2, identity, "", X_OK, AT_EMPTY_PATH) ||
      syscall(SYS_faccessat2, identity, "", R_OK, AT_EACCESS | AT_EMPTY_PATH)) error = errno;
#else
  error = ENOTSUP;
#endif
  int replies[2] = {-1, -1};
  if (!error && socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, replies)) error = errno;
  if (!error) {
    replies[0] = make_private(replies[0]);
    if (replies[0] < 0) error = errno;
    replies[1] = make_private(replies[1]);
    if (replies[1] < 0 && !error) error = errno;
  }
  if (!error) {
    Protocol::Request request{};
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
    ssize_t sent;
    do sent = sendmsg(descriptor_, &message, MSG_NOSIGNAL | MSG_DONTWAIT); while (sent < 0 && errno == EINTR);
    if (sent != sizeof request) error = sent < 0 ? errno : EIO;
  }
  close(identity);
  if (replies[1] >= 0) close(replies[1]);
  if (!error) error = receive_response(replies[0], response);
  if (replies[0] >= 0) close(replies[0]);
  return error;
}

}  // namespace idroid
