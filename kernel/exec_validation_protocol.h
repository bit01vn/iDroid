// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <cstdint>

namespace idroid {

// Fixed-width local Linux IPC between ikernel and its separately executed helper.
// The request carries two SCM_RIGHTS descriptors: an O_PATH file identity and
// the server end of a private reply socket. No guest paths or policy cross it.
struct ExecValidationProtocol {
  static constexpr uint32_t kMagic = 0x49564558;
  static constexpr uint32_t kVersion = 1;
  static constexpr uint32_t kInspect = 1;
  static constexpr unsigned kHeaderSize = 512;
  static constexpr int kServiceDescriptor = 3;
  static constexpr int kTimeoutMilliseconds = 5000;

  struct Request {
    uint32_t magic = kMagic;
    uint32_t version = kVersion;
    uint32_t operation = kInspect;
    uint32_t reserved = 0;
  };

  struct Response {
    uint32_t magic = kMagic;
    uint32_t version = kVersion;
    int32_t error = 0;
    uint32_t size = 0;
    int32_t process = 0;
    int32_t session = 0;
    char header[kHeaderSize]{};
  };
};
static_assert(sizeof(ExecValidationProtocol::Request) == 16);
static_assert(sizeof(ExecValidationProtocol::Response) == 536);

}  // namespace idroid
