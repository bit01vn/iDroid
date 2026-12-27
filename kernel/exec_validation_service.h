// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include "exec_validation_protocol.h"

namespace idroid {

class ExecValidationService {
 public:
  // Call only before starting host threads or enabling the guest subreaper.
  // The executable is native to the actual Linux host, not necessarily ARM64.
  // Returns a host errno. The default remains disabled unless start succeeds.
  static int start(const char* executable, int private_minimum);
  static bool enabled();
  static bool is_descriptor(int descriptor);

  // The caller holds its descriptor/fork guard and performs guest path/policy
  // decisions. Returns transport/pinning/permission errno; response.error is
  // separately the helper's descriptor-I/O errno. No failure means success.
  static int inspect(const char* host_path, ExecValidationProtocol::Response* response);

 private:
  static int descriptor_;
  static int private_minimum_;
};

}  // namespace idroid
