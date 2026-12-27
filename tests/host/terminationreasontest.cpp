// SPDX-License-Identifier: GPL-3.0-or-later
#include "../../kernel/termination_reason.h"
#include <cstdarg>
#include <cstdio>
#include <cstring>

namespace idroid {
uint32_t g_log_mask = 0;
char captured[512]{};
unsigned records = 0;
void logf(const char* format, ...) {
  ++records;
  va_list arguments;
  va_start(arguments, format);
  vsnprintf(captured, sizeof captured, format, arguments);
  va_end(arguments);
}
}

int main() {
  idroid::termination_reason::record(26, 370, 10, 0x8badf00d, 0, "");
  if (idroid::records != 1 || !strstr(idroid::captured, "namespace 0xa") ||
      !strstr(idroid::captured, "code 0x8badf00d") ||
      !strstr(idroid::captured, "pid 26 ends pid 370")) {
    std::puts("TERMINATION_REASON_MISSING");
    return 1;
  }
  std::puts(idroid::captured);
  std::puts("TERMINATION_REASON_OK");
}
