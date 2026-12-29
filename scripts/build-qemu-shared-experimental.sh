#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build a separate experimental binary; never replace the running QEMU.
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
baseline=${1:-"$root/build/host-kernel-tools/qemu"}
if [ ! -f "$baseline/configure" ]; then
  echo 'Supply the existing iDroid-patched QEMU 10.2 source directory.' >&2
  exit 2
fi
patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-experimental.patch"
multi_patch_file="$root/tools/linux_x86/patches/qemu-10.2-shared-tb-multi.patch"
patch --dry-run --forward --batch --fuzz=0 -d "$baseline" -p1 < "$patch_file"
mkdir -p "$root/build/host-kernel-tools"
workspace=$(mktemp -d "$root/build/host-kernel-tools/qemu-shared-run.XXXXXX")
cp -a "$baseline" "$workspace/source"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$patch_file"
patch --forward --batch --fuzz=0 -d "$workspace/source" -p1 < "$multi_patch_file"
cp "$root/tools/linux_x86/shared_tb/store.c" "$workspace/source/accel/tcg/idroid-shared-store.c"
cp "$root/tools/linux_x86/shared_tb/store.h" "$workspace/source/accel/tcg/store.h"
mkdir "$workspace/build"
cd "$workspace/build"
../source/configure --target-list=aarch64-linux-user --disable-system --disable-docs \
  --disable-tools --disable-guest-agent --disable-werror --disable-rust \
  --disable-slirp --disable-capstone --disable-plugins --extra-cflags=-O2
ninja -j 6 qemu-aarch64
printf 'Experimental binary: %s/build/qemu-aarch64\n' "$workspace"
