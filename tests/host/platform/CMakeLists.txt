# SPDX-License-Identifier: GPL-3.0-or-later

cmake_minimum_required(VERSION 3.22)
project(idroid_platform_seam_tests LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

enable_testing()

set(IDROID_KERNEL_INCLUDE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../../kernel")

function(add_platform_host_test target_name source_file)
  add_executable(${target_name} ${source_file})
  target_include_directories(${target_name} PRIVATE "${IDROID_KERNEL_INCLUDE_DIR}")
  target_compile_options(${target_name} PRIVATE
    -Wall -Wextra -Werror -Wpedantic -fno-exceptions -fno-rtti)
  add_test(NAME ${target_name} COMMAND ${target_name})
endfunction()

add_platform_host_test(guest_register_bank_test
  unit/domain/guest_register_bank_test.cpp)
add_platform_host_test(guest_memory_range_test
  unit/domain/guest_memory_range_test.cpp)
add_platform_host_test(guest_cpu_feature_profile_test
  unit/domain/guest_cpu_feature_profile_test.cpp)
add_platform_host_test(hardware_counter_scale_test
  unit/domain/hardware_counter_scale_test.cpp)
add_platform_host_test(tagged_pointer_masking_policy_test
  unit/domain/tagged_pointer_masking_policy_test.cpp)
add_platform_host_test(software_tagged_pointer_masking_policy_test
  unit/domain/software_tagged_pointer_masking_policy_test.cpp)
add_platform_host_test(passthrough_tagged_pointer_masking_policy_test
  unit/domain/passthrough_tagged_pointer_masking_policy_test.cpp)

add_platform_host_test(apply_syscall_result_to_guest_context_use_case_test
  unit/application/apply_syscall_result_to_guest_context_use_case_test.cpp)
add_platform_host_test(compute_guest_absolute_time_use_case_test
  unit/application/compute_guest_absolute_time_use_case_test.cpp)
add_platform_host_test(copy_guest_memory_use_case_test
  unit/application/copy_guest_memory_use_case_test.cpp)

add_platform_host_test(in_memory_guest_execution_context_adapter_test
  integration/infrastructure/in_memory_guest_execution_context_adapter_test.cpp)
add_platform_host_test(portable_monotonic_host_counter_adapter_test
  integration/infrastructure/portable_monotonic_host_counter_adapter_test.cpp)
add_platform_host_test(direct_guest_memory_access_adapter_test
  integration/infrastructure/direct_guest_memory_access_adapter_test.cpp)

add_platform_host_test(platform_seam_container_test
  integration/composition/platform_seam_container_test.cpp)
add_platform_host_test(widget_shedding_policy_test
  widget_shedding_policy_test.cpp)
add_platform_host_test(jetsam_capacity_policy_test
  jetsam_capacity_policy_test.cpp)
add_platform_host_test(exec_priority_policy_test
  exec_priority_policy_test.cpp)
