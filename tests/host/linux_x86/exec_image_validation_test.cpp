// SPDX-License-Identifier: GPL-3.0-or-later

// Link the actual proc.cpp validation entry point and its real path resolver and
// Darwin errno mapper using function-section garbage collection. Unrelated
// kernel subsystems are discarded; only logging and native TID-cache bookkeeping
// are supplied by the minimal test host below.
#include "darwin.h"
#include "exec_validation_service.h"
#include "path.h"
#include "proc.h"

#include <cerrno>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace idroid {
uint32_t g_log_mask = 0;
void logf(const char* format, ...) {
  va_list arguments;
  va_start(arguments, format);
  vfprintf(stderr, format, arguments);
  va_end(arguments);
}
namespace shm {
unsigned native_cache_clears = 0;
void clear_tid_cache() { ++native_cache_clears; }
}  // namespace shm
}  // namespace idroid

namespace {
int failures = 0;
char root[4096];
void check(const char* guest, int expected, const char* base = nullptr) {
  int actual = idroid::proc::validate_exec_image(guest, base);
  if (actual != expected) {
    fprintf(stderr, "FAIL: actual proc validator %s: expected Darwin errno %d, got %d\n", guest, expected, actual);
    ++failures;
  }
}
void image(const char* relative, const char* contents, mode_t mode = 0755) {
  char host[8192];
  snprintf(host, sizeof host, "%s%s", root, relative);
  int descriptor = open(host, O_CREAT | O_WRONLY | O_TRUNC | O_CLOEXEC, mode);
  if (descriptor < 0 || write(descriptor, contents, strlen(contents)) != static_cast<ssize_t>(strlen(contents)))
    abort();
  close(descriptor);
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 2 && argc != 3) return 2;
  bool native_control = argc == 3 && !strcmp(argv[2], "--native-control");
  if (!native_control) {
    int error = idroid::ExecValidationService::start(argv[1], 2000);
    if (error) { fprintf(stderr, "service startup errno=%d\n", error); return 1; }
  }
  char directory[] = "/tmp/idroid-exec-policy-XXXXXX";
  if (!mkdtemp(directory)) return 1;
  snprintf(root, sizeof root, "%s", directory);
  idroid::path::set_root(root);
  char host[8192];
  for (const char* child : {"/bin", "/scripts", "/var", "/var/jb", "/var/jb/bin"}) {
    snprintf(host, sizeof host, "%s%s", root, child);
    if (mkdir(host, 0755)) return 1;
  }
  image("/bin/interpreter", "NOT A SCRIPT\n");
  image("/bin/sh", "NOT A SCRIPT\n");
  image("/scripts/valid", "#! /bin/interpreter -x\nbody\n");
  image("/scripts/missing", "#!/bin/absent\n");
  image("/scripts/nested", "#!/scripts/valid\n");
  image("/scripts/relative", "#!interpreter\n");
  image("/scripts/denied", "NOEXEC", 0644);
  image("/scripts/fallback", "#!/bin/bash\n");
  image("/var/jb/bin/bash", "INTERPRETER\n");
  check("/bin/interpreter", 0);
  check("/scripts/valid", 0);
  check("/scripts/missing", idroid::darwin::ENOENT_);
  check("/scripts/nested", ENOEXEC);
  check("/scripts/denied", idroid::darwin::EACCES_);
  check("/bin/absent", idroid::darwin::ENOENT_);
  check("/scripts", idroid::darwin::EACCES_);
  check("interpreter", 0, "/bin");
  check("/scripts/relative", 0, "/bin");
  check("/scripts/fallback", idroid::darwin::ENOENT_);
  idroid::proc::g_sileo_enabled = true;
  check("/scripts/fallback", 0);
  idroid::proc::g_sileo_enabled = false;
  snprintf(host, sizeof host, "%s/scripts/pipe", root);
  if (mkfifo(host, 0755)) return 1;
  check("/scripts/pipe", idroid::darwin::EACCES_);
  unlink(host);
  for (const char* child : {"/bin/interpreter", "/bin/sh", "/scripts/valid", "/scripts/missing",
                           "/scripts/nested", "/scripts/relative", "/scripts/denied", "/scripts/fallback",
                           "/var/jb/bin/bash"}) {
    snprintf(host, sizeof host, "%s%s", root, child); unlink(host);
  }
  for (const char* child : {"/var/jb/bin", "/var/jb", "/var", "/scripts", "/bin"}) {
    snprintf(host, sizeof host, "%s%s", root, child); rmdir(host);
  }
  rmdir(root);
  printf("%s: actual proc exec validator: native=%d, paths, shebang, fallback and Darwin errno\n",
         failures ? "FAIL" : "PASS", native_control);
  return failures ? 1 : 0;
}
