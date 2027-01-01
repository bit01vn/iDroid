#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
qemu_build=${1:-"$root/build/phase-f1.6/qemu-plugin-build"}
out=${2:-"$root/build/phase-f1.6/f1_6_tb_profile.so"}
header="$qemu_build/qemu-bundle/usr/local/include/qemu-plugin.h"
if [ ! -r "$header" ]; then
  echo "missing QEMU plugin header: $header" >&2
  echo "configure/build QEMU with plugins enabled into $qemu_build first" >&2
  exit 2
fi
pkg-config --exists glib-2.0 || { echo 'missing glib-2.0 development package' >&2; exit 2; }
mkdir -p "$(dirname -- "$out")"
${CC:-cc} -shared -fPIC -O2 -Wall -Wextra -Werror \
  $(pkg-config --cflags glib-2.0) -I"$qemu_build/qemu-bundle/usr/local/include" \
  "$root/tools/linux_x86/profiling/f1_6_tb_profile.c" \
  -o "$out" $(pkg-config --libs glib-2.0)
printf 'built %s\n' "$out"
