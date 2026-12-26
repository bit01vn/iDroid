// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstddef>
#include <cstdint>

#include "platform/application/use_cases/apply_syscall_result_to_guest_context_use_case.hpp"
#include "platform/application/use_cases/compute_guest_absolute_time_use_case.hpp"
#include "platform/application/use_cases/copy_guest_memory_use_case.hpp"
#include "platform/domain/policies/passthrough_tagged_pointer_masking_policy.hpp"
#include "platform/domain/policies/software_tagged_pointer_masking_policy.hpp"
#include "platform/domain/policies/tagged_pointer_masking_policy.hpp"
#include "platform/domain/value_objects/guest_cpu_feature_profile.hpp"
#include "platform/domain/value_objects/guest_memory_range.hpp"
#include "platform/infrastructure/adapters/direct_guest_memory_access_adapter.hpp"
#include "platform/infrastructure/adapters/portable_monotonic_host_counter_adapter.hpp"

namespace idroid::platform::composition {

class PlatformSeamContainer final {
 public:
  PlatformSeamContainer(const domain::GuestCpuFeatureProfile& cpuFeatureProfile,
                        const domain::GuestMemoryRange& guestMemoryRange,
                        std::uint64_t backedGuestWindowBase,
                        std::uint8_t* backedHostMemory,
                        std::size_t backedHostByteLength) noexcept
      : cpu_feature_profile_(cpuFeatureProfile),
        active_masking_policy_(selectMaskingPolicy(cpuFeatureProfile)),
        host_counter_adapter_(),
        memory_access_adapter_(backedGuestWindowBase, backedHostMemory, backedHostByteLength),
        syscall_result_use_case_(),
        absolute_time_use_case_(host_counter_adapter_),
        copy_guest_memory_use_case_(
            guestMemoryRange, active_masking_policy_, memory_access_adapter_) {}

  [[nodiscard]] const domain::GuestCpuFeatureProfile& cpuFeatureProfile() const noexcept {
    return cpu_feature_profile_;
  }

  [[nodiscard]] const domain::TaggedPointerMaskingPolicy& taggedPointerMaskingPolicy()
      const noexcept {
    return active_masking_policy_;
  }

  [[nodiscard]] const application::ApplySyscallResultToGuestContextUseCase&
  syscallResultUseCase() const noexcept {
    return syscall_result_use_case_;
  }

  [[nodiscard]] const application::ComputeGuestAbsoluteTimeUseCase&
  absoluteTimeUseCase() const noexcept {
    return absolute_time_use_case_;
  }

  [[nodiscard]] const application::CopyGuestMemoryUseCase&
  copyGuestMemoryUseCase() const noexcept {
    return copy_guest_memory_use_case_;
  }

 private:
  [[nodiscard]] const domain::TaggedPointerMaskingPolicy& selectMaskingPolicy(
      const domain::GuestCpuFeatureProfile& profile) const noexcept {
    if (profile.requiresSoftwareTaggedPointerMasking()) {
      return software_masking_policy_;
    }
    return passthrough_masking_policy_;
  }

  domain::GuestCpuFeatureProfile cpu_feature_profile_;
  domain::SoftwareTaggedPointerMaskingPolicy software_masking_policy_{};
  domain::PassthroughTaggedPointerMaskingPolicy passthrough_masking_policy_{};
  const domain::TaggedPointerMaskingPolicy& active_masking_policy_;
  infrastructure::PortableMonotonicHostCounterAdapter host_counter_adapter_;
  infrastructure::DirectGuestMemoryAccessAdapter memory_access_adapter_;
  application::ApplySyscallResultToGuestContextUseCase syscall_result_use_case_;
  application::ComputeGuestAbsoluteTimeUseCase absolute_time_use_case_;
  application::CopyGuestMemoryUseCase copy_guest_memory_use_case_;
};

}  // namespace idroid::platform::composition
