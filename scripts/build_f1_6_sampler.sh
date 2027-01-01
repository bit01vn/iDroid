#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
qemu_build=${1:-"$root/build/phase-f1.6-fork/qemu-plugin-build"}
out=${2:-"$root/build/phase-f-followup/f1_6_sampled_profile.so"}
header_dir="$qemu_build/qemu-bundle/usr/local/include"
[ -r "$header_dir/qemu-plugin.h" ] || { echo 'missing QEMU plugin header' >&2; exit 2; }
mkdir -p "$(dirname -- "$out")"
${CC:-cc} -shared -fPIC -O2 -fvisibility=hidden -Wall -Wextra -Werror \
  $(pkg-config --cflags glib-2.0) -I"$header_dir" \
  "$root/tools/linux_x86/profiling/f1_6_sampled_profile.c" \
  -o "$out" $(pkg-config --libs glib-2.0)
printf 'built %s\n' "$out"
