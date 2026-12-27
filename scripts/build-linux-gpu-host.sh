#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Build gpu-host for Linux x86_64 against a prebuilt libreims_vgpu.so.
set -euo pipefail

REPO="$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
RVG="${IDROID_REIMS_VGPU_DIR:-$REPO/work/src/reims-vgpu}"
GPU_BUILD_DIR="${IDROID_GPU_BUILD_DIR:-$HOME/.local/share/idroid-x86/gpu-build}"
RUST_TARGET_DIR="${CARGO_TARGET_DIR:-$GPU_BUILD_DIR/rust-target}"
OUT="${IDROID_LINUX_GPU_HOST_OUT:-$REPO/build/linux-gpu/host}"
CXX_BIN="${CXX:-g++}"

REIMS_LIB="$RUST_TARGET_DIR/release/libreims_vgpu_c.so"
REIMS_COMPILE="$RUST_TARGET_DIR/release/reims-vgpu-compile"
if [ ! -f "$REIMS_LIB" ] && [ -f "$OUT/lib/libreims_vgpu.so" ]; then
  REIMS_LIB="$OUT/lib/libreims_vgpu.so"
fi
if [ ! -x "$REIMS_COMPILE" ] && [ -x "$OUT/bin/reims-vgpu-compile" ]; then
  REIMS_COMPILE="$OUT/bin/reims-vgpu-compile"
fi
if [ ! -f "$REIMS_LIB" ]; then
  echo "build-linux-gpu-host.sh: missing libreims_vgpu_c.so at $REIMS_LIB" >&2
  exit 1
fi

mkdir -p "$OUT/bin" "$OUT/lib"
if [ "$REIMS_LIB" != "$OUT/lib/libreims_vgpu.so" ]; then
  cp -f "$REIMS_LIB" "$OUT/lib/libreims_vgpu.so"
fi
if [ -x "$REIMS_COMPILE" ] && [ "$REIMS_COMPILE" != "$OUT/bin/reims-vgpu-compile" ]; then
  install -m 0755 "$REIMS_COMPILE" "$OUT/bin/reims-vgpu-compile"
fi

"$CXX_BIN" -std=c++17 -O2 -g -Wall -Wextra -Werror -Wno-unused-parameter -Wno-array-bounds \
  -I "$RVG/crates/reims-vgpu-graphics/include" \
  -I "$RVG/crates/reims-vgpu-c/include" \
  -I "$RVG/guest/kext/src" \
  -I "$REPO/kernel" \
  "$REPO/gpu/host/gpu-host.cpp" \
  -o "$OUT/bin/gpu-host" \
  -L "$OUT/lib" -l:libreims_vgpu.so -ldl -lpthread \
  -Wl,-rpath,'$ORIGIN/../lib:$ORIGIN'

echo "built $OUT/bin/gpu-host"
