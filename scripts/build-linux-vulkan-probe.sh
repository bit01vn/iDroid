#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
cd "$(dirname "$0")/.."
mkdir -p build/linux-gpu
"${CXX_HOST:-c++}" -std=c++20 -O2 -Wall -Wextra -Werror -Wno-missing-field-initializers \
  tools/linux_x86/vulkan_probe.cpp -lvulkan -o build/linux-gpu/vulkan-probe
"${CXX_HOST:-c++}" -std=c++20 -O2 -Wall -Wextra -Werror \
  tests/host/linux_x86/vulkan_device_policy_test.cpp -o build/linux-gpu/vulkan-device-policy-test
if [ -f work/src/reims-vgpu/crates/reims-vgpu-c/include/reims_vgpu.h ]; then
  "${CXX_HOST:-c++}" -std=c++20 -O2 -Wall -Wextra -Werror \
    -I work/src/reims-vgpu/crates/reims-vgpu-c/include tools/linux_x86/reims_device_probe.cpp \
    -ldl -o build/linux-gpu/reims-device-probe
fi
