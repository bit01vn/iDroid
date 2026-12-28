#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later

# Builds and verifies the Linux x86_64 host + ARM64 MicroVM artifacts:
#   1. build/linux-x86_64/platform-tests (C++20 host unit/integration tests)
#   2. build/linux-x86_64/fwprep         (native Linux x86_64 firmware prep tool)
#   3. build/linux-arm64/ikernel         (static Linux arm64 ikernel for MicroVM)
#   4. build/linux-arm64/p0probe         (static Linux arm64 substrate probe)
#   5. tests/host/linux_x86              (Python MicroVM orchestrator test suite)
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "[1/5] Building & running C++20 platform seam host tests (x86_64)..."
cmake -S tests/host/platform -B build/linux-x86_64/platform-tests -G Ninja -DCMAKE_BUILD_TYPE=Debug >/dev/null
cmake --build build/linux-x86_64/platform-tests
ctest --test-dir build/linux-x86_64/platform-tests --output-on-failure

echo "[2/5] Building fwprep natively for Linux x86_64..."
mkdir -p build/linux-x86_64
(
  cd tools/fwprep
  CGO_ENABLED=1 ./with-apfs.sh build -trimpath -ldflags="-s -w" -o "$ROOT/build/linux-x86_64/fwprep" .
)

echo "[3/5] Cross-compiling static ikernel for Linux aarch64 MicroVM..."
cmake -S . -B build/linux-arm64 -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo \
  -DCMAKE_SYSTEM_NAME=Linux \
  -DCMAKE_SYSTEM_PROCESSOR=aarch64 \
  -DCMAKE_CXX_COMPILER=aarch64-linux-gnu-g++ \
  -DCMAKE_ASM_COMPILER=aarch64-linux-gnu-gcc >/dev/null
cmake --build build/linux-arm64

echo "[4/5] Cross-compiling static p0probe + verifying LinuxArm64UcontextAdapter on aarch64..."
aarch64-linux-gnu-gcc -O2 -static spikes/p0probe.c -o build/linux-arm64/p0probe
printf '#include "platform/infrastructure/adapters/linux_arm64_ucontext_adapter.hpp"\n' | \
  aarch64-linux-gnu-g++ -std=c++20 -Wall -Wextra -Werror -Wpedantic -fno-exceptions -fno-rtti \
  -Ikernel -x c++ -fsyntax-only -

echo "[5/5] Running Python Linux x86_64 MicroVM orchestrator test suite..."
PYTHONPATH="$ROOT" python3 -m unittest \
  tests/host/linux_x86/unit/domain/test_micro_vm_resource_profile.py \
  tests/host/linux_x86/unit/domain/test_micro_vm_image_bundle.py \
  tests/host/linux_x86/unit/domain/test_qemu_command_specification.py \
  tests/host/linux_x86/unit/domain/test_substrate_probe_evaluation_report.py \
  tests/host/linux_x86/unit/domain/test_host_kernel_launch_configuration.py \
  tests/host/linux_x86/unit/domain/test_vulkan_icd_selection_result.py \
  tests/host/linux_x86/unit/domain/test_performance_sample.py \
  tests/host/linux_x86/unit/application/test_build_qemu_arm64_micro_vm_command_use_case.py \
  tests/host/linux_x86/unit/application/test_build_host_kernel_launch_command_use_case.py \
  tests/host/linux_x86/unit/application/test_evaluate_substrate_probe_output_use_case.py \
  tests/host/linux_x86/unit/application/test_select_linux_vulkan_icd_use_case.py \
  tests/host/linux_x86/unit/application/test_summarize_performance_run.py \
  tests/host/linux_x86/integration/infrastructure/test_filesystem_vulkan_icd_manifest_catalog_adapter.py \
  tests/host/linux_x86/integration/infrastructure/test_linux_process_sample_source.py \
  tests/host/linux_x86/integration/infrastructure/test_qemu_system_aarch64_command_builder_adapter.py \
  tests/host/linux_x86/integration/infrastructure/test_p0_probe_stdout_parser_adapter.py \
  tests/host/linux_x86/integration/infrastructure/test_synthetic_macho_fixture_writer_adapter.py \
  tests/host/linux_x86/integration/presentation/test_linux_x86_micro_vm_cli_controller.py \
  tests/host/linux_x86/integration/composition/test_linux_x86_micro_vm_container.py \
  tests/host/linux_x86/unit/test_host_audio.py \
  tests/host/linux_x86/unit/test_host_cpu_topology.py \
  tests/host/linux_x86/unit/test_location_fix.py \
  tests/host/linux_x86/unit/test_network_snapshot.py \
  tests/host/linux_x86/unit/test_network_service.py \
  tests/host/linux_x86/unit/test_linux_network_source.py \
  tests/host/linux_x86/unit/test_file_network_status_reader.py \
  tests/host/linux_x86/integration/test_network_snapshot_publisher.py \
  tests/host/linux_x86/integration/test_network_http.py \
  tests/host/linux_x86/unit/test_geoclue_location_source.py \
  tests/host/linux_x86/unit/test_battery_location_sink.py \
  tests/host/linux_x86/unit/test_location_service.py \
  tests/host/linux_x86/integration/test_location_http.py \
  tests/host/linux_x86/integration/test_location_unix_transport.py \
  tests/host/linux_x86/integration/test_gpu_blur_startup.py \
  tests/host/linux_x86/integration/test_panel_runtime.py \
  tests/host/linux_x86/integration/test_session_lifecycle.py -v

echo "[OK] All Linux x86_64 + ARM64 MicroVM builds and tests passed."
