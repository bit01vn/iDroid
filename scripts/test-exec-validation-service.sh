#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later

# Positive firmware-free coverage of the actual translated exec-validation path.
# The older translation script additionally reports unsupported raw clone/unshare
# contracts and intentionally remains nonzero for those substrate diagnostics.
set -eu
if [ "$#" -ne 1 ] || [ "$(uname -sm)" != 'Linux x86_64' ]; then
  echo "usage (on x86_64 Linux/WSL 2): $0 QEMU_AARCH64" >&2
  exit 2
fi
translator=$(command -v "$1")
workspace=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
temporary_directory=$(mktemp -d)
trap 'rm -f -- "$temporary_directory"/*; rmdir -- "$temporary_directory"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
compiler=${CXX:-g++}
cross_compiler=${AARCH64_CXX:-aarch64-linux-gnu-g++}
test_directory=$workspace/tests/host/linux_x86
"$compiler" -std=c++20 -O2 -static -Wall -Wextra -Werror -I"$workspace/kernel" \
  "$workspace/tools/exec_validation_server.cpp" -o "$temporary_directory/helper"
"$compiler" -std=c++20 -O2 -static -Wall -Wextra -Werror -I"$workspace/kernel" \
  "$test_directory/exec_validation_fault_server.cpp" -o "$temporary_directory/bad-helper"
"$compiler" -std=c++20 -O2 -static -pthread -Wall -Wextra -Werror -I"$workspace/kernel" \
  "$test_directory/exec_validation_service_test.cpp" "$workspace/kernel/exec_validation_service.cpp" \
  -o "$temporary_directory/native-service-test"
"$cross_compiler" -std=c++20 -O2 -static -pthread -Wall -Wextra -Werror -I"$workspace/kernel" \
  "$test_directory/exec_validation_service_test.cpp" "$workspace/kernel/exec_validation_service.cpp" \
  -o "$temporary_directory/translated-service-test"
"$cross_compiler" -std=c++20 -O1 -static -pthread -ffunction-sections -fdata-sections \
  -Wl,--gc-sections -U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0 -I"$workspace/kernel" \
  "$test_directory/exec_image_validation_test.cpp" "$workspace/kernel/proc.cpp" \
  "$workspace/kernel/path.cpp" "$workspace/kernel/darwin.cpp" \
  "$workspace/kernel/exec_validation_service.cpp" -o "$temporary_directory/policy-test"
python3 "$test_directory/run_exec_validation_service_tests.py" "$translator" \
  "$temporary_directory/native-service-test" "$temporary_directory/translated-service-test" \
  "$temporary_directory/policy-test" "$temporary_directory/helper" "$temporary_directory/bad-helper"
