// SPDX-License-Identifier: GPL-3.0-or-later

#include "exec_validation_protocol.h"

#include <cerrno>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

namespace {
using Protocol = idroid::ExecValidationProtocol;

Protocol::Response inspect(int identity) {
  Protocol::Response response{};
  struct stat status{};
  if (fstat(identity, &status)) response.error = errno;
  else if (!S_ISREG(status.st_mode)) response.error = EACCES;
  if (response.error) return response;
  char pinned[64];
  snprintf(pinned, sizeof pinned, "/proc/self/fd/%d", identity);
  int descriptor = open(pinned, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
  if (descriptor < 0) { response.error = errno; return response; }
  ssize_t count;
  do count = pread(descriptor, response.header, sizeof response.header, 0); while (count < 0 && errno == EINTR);
  if (count < 0) response.error = errno;
  else response.size = static_cast<uint32_t>(count);
  close(descriptor);
  return response;
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 2 || strcmp(argv[1], "--serve")) return 2;
  int kind = 0;
  socklen_t length = sizeof kind;
  if (getsockopt(Protocol::kServiceDescriptor, SOL_SOCKET, SO_TYPE, &kind, &length) ||
      kind != SOCK_SEQPACKET) return 2;
  Protocol::Response ready{};
  ready.process = getpid();
  ready.session = getsid(0);
  if (send(Protocol::kServiceDescriptor, &ready, sizeof ready, MSG_NOSIGNAL) != sizeof ready) return 1;
  for (;;) {
    Protocol::Request request{};
    iovec data{&request, sizeof request};
    alignas(cmsghdr) char ancillary[CMSG_SPACE(8 * sizeof(int))]{};
    msghdr message{};
    message.msg_iov = &data;
    message.msg_iovlen = 1;
    message.msg_control = ancillary;
    message.msg_controllen = sizeof ancillary;
    ssize_t count;
    do count = recvmsg(Protocol::kServiceDescriptor, &message, MSG_CMSG_CLOEXEC | MSG_TRUNC);
    while (count < 0 && errno == EINTR);
    if (count <= 0) return count < 0 ? 1 : 0;
    int descriptors[8];
    unsigned received = 0;
    for (cmsghdr* rights = CMSG_FIRSTHDR(&message); rights; rights = CMSG_NXTHDR(&message, rights)) {
      if (rights->cmsg_level != SOL_SOCKET || rights->cmsg_type != SCM_RIGHTS) continue;
      size_t total = (rights->cmsg_len - CMSG_LEN(0)) / sizeof(int);
      for (size_t index = 0; index < total; ++index) {
        int descriptor;
        memcpy(&descriptor, CMSG_DATA(rights) + index * sizeof(int), sizeof descriptor);
        if (received < 8) descriptors[received++] = descriptor;
        else close(descriptor);
      }
    }
    bool valid = count == sizeof request && received == 2 &&
                 !(message.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) &&
                 request.magic == Protocol::kMagic && request.version == Protocol::kVersion &&
                 request.operation == Protocol::kInspect && !request.reserved;
    if (received == 2) {
      Protocol::Response response{};
      if (valid) response = inspect(descriptors[0]);
      else response.error = EPROTO;
      response.process = getpid();
      response.session = getsid(0);
      // Only a connected seqpacket socket is a valid reply destination.
      // MSG_DONTWAIT prevents an abandoned/full reply from blocking all clients.
      int reply_kind = 0;
      socklen_t reply_length = sizeof reply_kind;
      if (!getsockopt(descriptors[1], SOL_SOCKET, SO_TYPE, &reply_kind, &reply_length) &&
          reply_kind == SOCK_SEQPACKET)
        (void)send(descriptors[1], &response, sizeof response, MSG_NOSIGNAL | MSG_DONTWAIT);
    }
    for (unsigned index = 0; index < received; ++index) close(descriptors[index]);
  }
}
