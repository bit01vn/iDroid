#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later

# Run firmware-free ARM64 substrate checks through a Linux user-mode translator.
set -eu

if [ "$#" -ne 1 ]; then
  echo "usage: $0 QEMU_AARCH64" >&2
  exit 2
fi
case "$(uname -sm)" in
  "Linux x86_64") ;;
  *) echo "Run this test on x86_64 Linux (including WSL 2)." >&2; exit 2 ;;
esac

translator=$(command -v "$1") || { echo "Cannot find translator: $1" >&2; exit 2; }
workspace=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
temporary_directory=$(mktemp -d)
trap 'rm -f -- "$temporary_directory/darwin-trap" "$temporary_directory/shared-clone" "$temporary_directory/private-files" "$temporary_directory/process-vm-rw" "$temporary_directory/dcz-blocksize" "$temporary_directory/mremap-zero-alias" "$temporary_directory/table-lookup" "$temporary_directory/indirect-dispatch" "$temporary_directory/jit-cacheline"; rmdir -- "$temporary_directory"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

compiler=${AARCH64_CC:-aarch64-linux-gnu-gcc}
test_directory=$workspace/tests/host/linux_x86
"$compiler" -std=c11 -O2 -static -pthread -Wall -Wextra -Werror \
  "$test_directory/translated_darwin_trap_test.c" -o "$temporary_directory/darwin-trap"
"$compiler" -std=c11 -O2 -static -Wall -Wextra -Werror \
  "$test_directory/translated_shared_clone_test.c" -o "$temporary_directory/shared-clone"
"$compiler" -std=c11 -O2 -static -pthread -Wall -Wextra -Werror \
  "$test_directory/translated_private_files_test.c" -o "$temporary_directory/private-files"
"$compiler" -std=c11 -O2 -static -Wall -Wextra -Werror \
  "$test_directory/translated_process_vm_rw_test.c" -o "$temporary_directory/process-vm-rw"
"$compiler" -std=c11 -O2 -static -Wall -Wextra -Werror \
  "$test_directory/translated_dcz_blocksize_test.c" -o "$temporary_directory/dcz-blocksize"
"$compiler" -std=c11 -O2 -static -Wall -Wextra -Werror \
  "$test_directory/translated_mremap_zero_alias_test.c" -o "$temporary_directory/mremap-zero-alias"

"$compiler" -std=c11 -O2 -static -Wall -Wextra -Werror \
  "$test_directory/translated_table_lookup_test.c" -o "$temporary_directory/table-lookup"

"$compiler" -std=c11 -O2 -static -Wall -Wextra -Werror \
  "$test_directory/translated_indirect_dispatch_test.c" -o "$temporary_directory/indirect-dispatch"
"$compiler" -std=c11 -O2 -static -Wall -Wextra -Werror \
  "$test_directory/translated_jit_cacheline_test.c" -o "$temporary_directory/jit-cacheline"

status=0
if ! timeout --verbose 30s "$translator" "$temporary_directory/darwin-trap" --translated; then
  echo "Darwin syscall routing check failed." >&2
  status=1
fi
if ! timeout --verbose 30s "$translator" "$temporary_directory/shared-clone"; then
  echo "Shared-address process creation check failed." >&2
  status=1
fi
if ! timeout --verbose 30s "$translator" "$temporary_directory/shared-clone" --sigchld; then
  echo "Shared-address creation with SIGCHLD also fails its result contract." >&2
  status=1
fi
if ! timeout --verbose 30s "$translator" "$temporary_directory/private-files"; then
  echo "Private-thread descriptor isolation check failed." >&2
  status=1
fi
if ! timeout --verbose 30s "$translator" "$temporary_directory/process-vm-rw"; then
  echo "Translated process_vm_readv/writev check failed." >&2
  status=1
fi
if ! timeout --verbose 30s "$translator" -cpu max,pauth=off "$temporary_directory/dcz-blocksize"; then
  echo "Translated 64-byte DC ZVA blocksize check failed." >&2
  status=1
fi
if ! timeout --verbose 30s "$translator" -cpu max,pauth=off "$temporary_directory/mremap-zero-alias"; then
  echo "Translated mremap(old_size=0) shared alias check failed." >&2
  status=1
fi
if ! IDROID_QEMU_AARCH64="$translator" python3 "$workspace/scripts/test_panel_scan.py"; then
  echo "Translated panel scan change detection failed." >&2
  status=1
fi
if ! timeout --verbose 30s "$translator" "$temporary_directory/table-lookup"; then
  echo "Translated table lookup check failed." >&2
  status=1
fi
if ! timeout --verbose 30s "$translator" "$temporary_directory/indirect-dispatch"; then
  echo "Translated indirect dispatch and code invalidation check failed." >&2
  status=1
fi
for backing in file remap; do
  for stride in fixed runtime; do
    set --
    [ "$backing" = file ] || set -- "$@" --remap
    [ "$stride" = fixed ] || set -- "$@" --runtime-stride
    if ! timeout --verbose 30s "$translator" -cpu max,pauth=off "$temporary_directory/jit-cacheline" "$@"; then
      echo "Translated JIT cache-line check failed ($backing/$stride)." >&2
      status=1
    fi
  done
done

exit "$status"
