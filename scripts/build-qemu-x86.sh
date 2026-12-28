#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
if ! command -v meson >/dev/null 2>&1 ||
   ! pkg-config --exists glib-2.0 zlib; then
  echo 'Install Meson, Ninja, pkg-config, GLib and zlib development packages.' >&2
  exit 2
fi
# Extra flags apply on reconfigure too, regardless of inherited CFLAGS.
qemu_cpu_flags="-O3 ${IDROID_QEMU_MARCH:--march=x86-64-v3} -mssse3"
mkdir -p "$root/build/host-kernel-tools/qemu-user-build"
cd "$root/build/host-kernel-tools/qemu-user-build"
"$root/build/host-kernel-tools/qemu/configure" --target-list=aarch64-linux-user --disable-system --disable-docs --disable-tools --disable-guest-agent --disable-werror --disable-rust --disable-slirp --disable-capstone --disable-plugins \
  --extra-cflags="$qemu_cpu_flags" --extra-cxxflags="$qemu_cpu_flags"
ninja -j 6 qemu-aarch64
