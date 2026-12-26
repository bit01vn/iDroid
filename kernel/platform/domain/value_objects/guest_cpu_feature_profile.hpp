// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstdint>

namespace idroid::platform::domain {

class GuestCpuFeatureProfile final {
 public:
  enum class TaggedPointerHardwareMode : std::uint8_t {
    kHardwareArm64TopByteIgnore = 0,
    kHardwareIntelLamOrAmdUai = 1,
    kSoftwareMasking = 2,
  };

  [[nodiscard]] static constexpr GuestCpuFeatureProfile forQemuArm64MicroVm(
      std::uint32_t cpuCount) noexcept {
    const std::uint32_t clampedCpus = clampCpuCount(cpuCount);
    return GuestCpuFeatureProfile(
        clampedCpus,
        false,  // hasPointerAuthentication (fwprep -nopauth for QEMU TCG)
        true,   // hasLseAtomics
        true,   // hasLse2Atomics
        true,   // hasRcpcLoadAcquire
        true,   // hasFp16
        true,   // hasDotProduct
        true,   // hasJavascriptConversion
        true,   // hasAesAndShaCrypto
        TaggedPointerHardwareMode::kHardwareArm64TopByteIgnore);
  }

  [[nodiscard]] static constexpr GuestCpuFeatureProfile forHybridX86Jit(
      std::uint32_t cpuCount,
      bool hostSupportsHardwareTaggedPointers) noexcept {
    const std::uint32_t clampedCpus = clampCpuCount(cpuCount);
    const TaggedPointerHardwareMode tbiMode =
        hostSupportsHardwareTaggedPointers
            ? TaggedPointerHardwareMode::kHardwareIntelLamOrAmdUai
            : TaggedPointerHardwareMode::kSoftwareMasking;
    return GuestCpuFeatureProfile(
        clampedCpus,
        false,  // hasPointerAuthentication (fwprep -nopauth)
        true,   // hasLseAtomics (emitted via LOCK CMPXCHG / LOCK XADD)
        false,  // hasLse2Atomics
        false,  // hasRcpcLoadAcquire (fwprep -ldar lowers LDAPR -> LDAR)
        true,   // hasFp16
        true,   // hasDotProduct
        true,   // hasJavascriptConversion
        true,   // hasAesAndShaCrypto
        tbiMode);
  }

  [[nodiscard]] constexpr std::uint32_t cpuCount() const noexcept {
    return cpu_count_;
  }

  [[nodiscard]] constexpr TaggedPointerHardwareMode taggedPointerHardwareMode() const noexcept {
    return tagged_pointer_hardware_mode_;
  }

  [[nodiscard]] constexpr bool requiresSoftwareTaggedPointerMasking() const noexcept {
    return tagged_pointer_hardware_mode_ == TaggedPointerHardwareMode::kSoftwareMasking;
  }

  [[nodiscard]] constexpr bool requiresFwprepNoPauthRewrite() const noexcept {
    return !has_pointer_authentication_;
  }

  [[nodiscard]] constexpr bool requiresFwprepLdarRewrite() const noexcept {
    return !has_rcpc_load_acquire_;
  }

  [[nodiscard]] constexpr bool requiresFwprepNoLse2Rewrite() const noexcept {
    return !has_lse2_atomics_;
  }

  // Matches XNU osfmk/arm/cpu_capabilities.h and kernel/commpage.cpp bit definitions.
  [[nodiscard]] constexpr std::uint64_t computeDarwinCapabilities64() const noexcept {
    std::uint64_t capabilities =
        0x20ull |    // kCache64
        0x80ull |    // kFastThreadLocalStorage
        0x100ull |   // kHasAdvSIMD
        0x400ull |   // kHasVfp
        0x800ull |   // kHasUCNormalMemory
        0x1000ull |  // kHasEvent
        0x2000ull;   // kHasFMA

    capabilities |= static_cast<std::uint64_t>(cpu_count_ & 0xFFu) << 16;
    if (cpu_count_ == 1) {
      capabilities |= 0x8000ull;
    }
    if (has_fp16_) {
      capabilities |= 0x8ull;    // FP16
      capabilities |= 0x200ull;  // AdvSIMD HPFPCvt
    }
    if (has_aes_and_sha_crypto_) {
      capabilities |= 0x01000000ull;  // ARMv8 crypto
      capabilities |= 0x04000000ull;  // CRC32
    }
    if (has_lse_atomics_) {
      capabilities |= 0x02000000ull;  // LSE
    }
    if (has_dot_product_) {
      capabilities |= 0x40000000000ull;  // DotProd
    }
    if (has_rcpc_load_acquire_) {
      capabilities |= 0x1000000000000ull;  // LRCPC
    }
    if (has_javascript_conversion_) {
      capabilities |= 0x4000000000000ull;  // JSCVT
    }
    if (has_pointer_authentication_) {
      capabilities |= 0x8000000000000ull;  // PACA
    }
    if (has_lse2_atomics_) {
      capabilities |= 0x40000000000000ull;  // LSE2
    }
    return capabilities;
  }

 private:
  [[nodiscard]] static constexpr std::uint32_t clampCpuCount(std::uint32_t cpuCount) noexcept {
    if (cpuCount == 0) {
      return 1;
    }
    if (cpuCount > 255) {
      return 255;
    }
    return cpuCount;
  }

  constexpr GuestCpuFeatureProfile(std::uint32_t cpuCount,
                                   bool hasPointerAuthentication,
                                   bool hasLseAtomics,
                                   bool hasLse2Atomics,
                                   bool hasRcpcLoadAcquire,
                                   bool hasFp16,
                                   bool hasDotProduct,
                                   bool hasJavascriptConversion,
                                   bool hasAesAndShaCrypto,
                                   TaggedPointerHardwareMode taggedPointerHardwareMode) noexcept
      : cpu_count_(cpuCount),
        has_pointer_authentication_(hasPointerAuthentication),
        has_lse_atomics_(hasLseAtomics),
        has_lse2_atomics_(hasLse2Atomics),
        has_rcpc_load_acquire_(hasRcpcLoadAcquire),
        has_fp16_(hasFp16),
        has_dot_product_(hasDotProduct),
        has_javascript_conversion_(hasJavascriptConversion),
        has_aes_and_sha_crypto_(hasAesAndShaCrypto),
        tagged_pointer_hardware_mode_(taggedPointerHardwareMode) {}

  std::uint32_t cpu_count_;
  bool has_pointer_authentication_;
  bool has_lse_atomics_;
  bool has_lse2_atomics_;
  bool has_rcpc_load_acquire_;
  bool has_fp16_;
  bool has_dot_product_;
  bool has_javascript_conversion_;
  bool has_aes_and_sha_crypto_;
  TaggedPointerHardwareMode tagged_pointer_hardware_mode_;
};

}  // namespace idroid::platform::domain
