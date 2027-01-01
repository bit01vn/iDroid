#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE_SOURCE="${ROOT}/build/host-kernel-tools/qemu"
ISOLATED_ROOT="${ROOT}/build/phase-f1.6-fork"
ISOLATED_SOURCE="${ISOLATED_ROOT}/qemu-src"
BUILD_DIR="${ISOLATED_ROOT}/qemu-plugin-build"
PATCH="${ROOT}/tools/linux_x86/patches/qemu-10.2-plugin-postfork-vcpu-reset.patch"

if [[ ! -d "${ISOLATED_SOURCE}" ]]; then
    mkdir -p "${ISOLATED_ROOT}"
    cp -a "${BASE_SOURCE}" "${ISOLATED_SOURCE}"
fi
# Validate every exported hunk; a marker alone can hide a partially applied patch.
if git -C "${ISOLATED_SOURCE}" apply --reverse --check "${PATCH}" 2>/dev/null; then
    :
elif git -C "${ISOLATED_SOURCE}" apply --check "${PATCH}"; then
    git -C "${ISOLATED_SOURCE}" apply "${PATCH}"
else
    printf 'Isolated QEMU source has a partial or incompatible patch; inspect %s\n' "${ISOLATED_SOURCE}" >&2
    exit 1
fi
mkdir -p "${BUILD_DIR}"
if [[ ! -f "${BUILD_DIR}/build.ninja" ]]; then
    (
        cd "${BUILD_DIR}"
        "${ISOLATED_SOURCE}/configure" \
            --target-list=aarch64-linux-user --disable-system --disable-docs \
            --disable-tools --disable-guest-agent --disable-werror --disable-rust \
            --disable-slirp --disable-capstone \
            --extra-cflags='-O3 -march=x86-64-v3 -mssse3' \
            --extra-cxxflags='-O3 -march=x86-64-v3 -mssse3'
    )
fi
ninja -C "${BUILD_DIR}" -j4 qemu-aarch64
sha256sum "${PATCH}" \
    "${ISOLATED_SOURCE}/include/qemu/plugin.h" \
    "${ISOLATED_SOURCE}/include/qemu/plugin-event.h" \
    "${ISOLATED_SOURCE}/include/qemu/qemu-plugin.h" \
    "${ISOLATED_SOURCE}/linux-user/main.c" \
    "${ISOLATED_SOURCE}/plugins/api.c" \
    "${ISOLATED_SOURCE}/plugins/core.c" > "${ISOLATED_ROOT}/source-inputs.sha256"
printf 'Built isolated QEMU: %s\n' "${BUILD_DIR}/qemu-aarch64"
