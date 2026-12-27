// SPDX-License-Identifier: GPL-3.0-or-later

#include "exec_validation_protocol.h"

#include <cerrno>
#include <cstring>
#include <sys/socket.h>
#include <unistd.h>

int main(int argc, char** argv) {
  using Protocol = idroid::ExecValidationProtocol;
  if (argc != 2 || strcmp(argv[1], "--serve")) return 2;
  Protocol::Response response{};
  response.process = getpid();
  response.session = getsid(0);
  if (strstr(argv[0], "bad-ready")) response.magic = 0;
  if (strstr(argv[0], "timeout-ready")) { sleep(7); return 0; }
  if (send(3, &response, sizeof response, MSG_NOSIGNAL) != sizeof response) return 1;
  if (!response.magic) return 0;
  Protocol::Request request{};
  iovec data{&request, sizeof request};
  alignas(cmsghdr) char ancillary[CMSG_SPACE(2 * sizeof(int))]{};
  msghdr message{};
  message.msg_iov = &data;
  message.msg_iovlen = 1;
  message.msg_control = ancillary;
  message.msg_controllen = sizeof ancillary;
  if (recvmsg(3, &message, MSG_CMSG_CLOEXEC) <= 0) return 1;
  auto* rights = CMSG_FIRSTHDR(&message);
  if (!rights || rights->cmsg_len != CMSG_LEN(2 * sizeof(int))) return 1;
  int descriptors[2];
  memcpy(descriptors, CMSG_DATA(rights), sizeof descriptors);
  if (strstr(argv[0], "short-reply"))
    (void)send(descriptors[1], &response, 1, MSG_NOSIGNAL);
  else if (strstr(argv[0], "bad-reply")) {
    response.size = Protocol::kHeaderSize + 1;
    (void)send(descriptors[1], &response, sizeof response, MSG_NOSIGNAL);
  }
  close(descriptors[0]);
  close(descriptors[1]);
  close(3);
  return 0;
}
