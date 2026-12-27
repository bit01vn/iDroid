# Architecture & SOLID Implementation Plan — `IdroidPlatformSeamModule`

- **Language / Stack:** `cpp20`
- **Architecture Pattern:** `clean-hexagonal`
- **Source Root:** `kernel/platform` | **Test Root:** `tests/host/platform`

## 1. Requirement Decomposition & Domain Invariants

**Summary:** Introduce a clean SOLID L0/L1 platform seam inside ikernel separating XNU trap context, Apple 24 MHz timebase calculation, target CPU capability profiles, and TBI-aware guest memory access from AArch64-specific host primitives, enabling portable x86_64 host unit tests and paving the way for QEMU arm64 MicroVM + native x86_64 GPU/UI and future hybrid JIT.

### Functional Requirements
- FR-01: Represent AArch64 guest CPU state (x0-x30, sp, pc, pstate, tpidr_el0, tpidrro_el0) independently of Linux ucontext_t.
- FR-02: Encode Darwin BSD and Mach syscall return conventions (x0/x1 outputs, PSTATE carry bit 29 on errno, EINTR restart frame preservation) through an abstract GuestExecutionContextPort.
- FR-03: Compute Apple 24 MHz mach_absolute_time and saturating nanosecond deadlines from any host monotonic counter frequency via HostCounterPort and Q64.64 fixed-point scaling.
- FR-04: Support explicit target GuestCpuFeatureProfile independent of host AT_HWCAP, driving Darwin cpu_capabilities64 bitmasks and fwprep rewrite flags (-nopauth, -ldar, -nolse2).
- FR-05: Support pluggable TaggedPointerMaskingPolicy (Hybrid: hardware passthrough for arm64 TBI or Linux 6.4+ Intel LAM/AMD UAI vs software bit [63:56] stripping) applied before guest memory bounds checks.

### Domain Invariants (Never Violated)
- INV-01: GuestMemoryRange bounds must be 16 KiB (0x4000) page-aligned with start >= 0x100000000 and end <= 0x3000000000, and address+length must never wrap uint64_t.
- INV-02: HardwareCounterScale rejects zero host frequency and saturates tick-to-nanosecond conversions at UINT64_MAX instead of wrapping.
- INV-03: GuestRegisterBank enforces register index < 31 and isolates PSTATE carry flag (bit 29) without corrupting other condition flags.
- INV-04: CopyGuestMemoryUseCase always strips/normalizes top-byte tags via TaggedPointerMaskingPolicy before validating GuestMemoryRange membership.

### Edge Cases & Failure Modes
- Address+length integer overflow near UINT64_MAX in CopyGuestMemoryUseCase must be rejected cleanly with false (EFAULT).
- Tagged pointers with non-zero top byte (e.g. 0xB400000180000000) must normalize to 0x0000000180000000 under SoftwareTaggedPointerMaskingPolicy and pass bounds checks.
- Zero-length memory copies inside valid guest memory succeed without dereferencing null host pointers; zero-length copies outside guest memory fail.
- Host counter frequency equal to 0 or backward counter sample (current < boot) must not underflow or divide by zero.
- BSD EINTR on restartable syscalls rolls back restartPc to pc - 4 and snapshots original x0, x16, and pstate.

### Non-Functional Constraints
- NFR-01: Zero Linux or AArch64-only headers inside kernel/platform/domain/ and kernel/platform/application/ so the semantic core compiles and tests natively on x86_64 hosts.
- NFR-02: Zero heap allocations on hot trap and timebase paths (no exceptions, no RTTI, compatible with -fno-exceptions -fno-rtti).
- NFR-03: Preserve 100% compatibility with existing Android arm64 and native Linux arm64 builds.
- NFR-04: Every new source file carries SPDX-License-Identifier: GPL-3.0-or-later on line 1.

## 2. Clarification Gate Status
- **Gate Status:** `CLEAR (0 unresolved ambiguities)`

| Clarified Question | Locked Engineering Decision | Impacted Units |
|---|---|---|
| Guest CPU execution architecture for Linux x86_64? | MicroVM / QEMU System arm64 running unmodified ikernel arm64 with native x86_64 GPU/UI first, keeping platform seam open for future in-process JIT. | `GuestCpuFeatureProfile`, `PlatformSeamContainer` |
| Milestone 1 delivery scope? | Platform Seam SOLID Refactor + Host Unit Tests first: extract platform ports, GuestExecutionContextPort, HostCounterPort, and keep arm64 100% intact. | `GuestExecutionContextPort`, `HostCounterPort`, `ApplySyscallResultToGuestContextUseCase`, `ComputeGuestAbsoluteTimeUseCase` |
| Top-Byte Ignore (TBI) & Pointer Auth strategy on x86_64? | Hybrid strategy: fwprep -nopauth plus software TBI masking with automatic upgrade to hardware passthrough when arm64 TBI or Intel LAM / AMD UAI is active. | `GuestCpuFeatureProfile`, `TaggedPointerMaskingPolicy`, `SoftwareTaggedPointerMaskingPolicy`, `PassthroughTaggedPointerMaskingPolicy`, `PlatformSeamContainer` |
| Initial GPU and Display presenter strategy for Linux x86_64? | Panel Link (panel.py / web-panel.py) + gpu-host Shared Surface RAM (Clause G5) first, upgrading to Wayland DMA-BUF in a later milestone. | `GuestCpuFeatureProfile` |

## 3. SOLID Component & Dependency Graph

```mermaid
flowchart TD
    TaggedPointerMaskingPolicy["TaggedPointerMaskingPolicy (domain)"]
    SoftwareTaggedPointerMaskingPolicy["SoftwareTaggedPointerMaskingPolicy (domain)"]
    PassthroughTaggedPointerMaskingPolicy["PassthroughTaggedPointerMaskingPolicy (domain)"]
    GuestExecutionContextPort["GuestExecutionContextPort (domain)"]
    HostCounterPort["HostCounterPort (domain)"]
    GuestMemoryAccessPort["GuestMemoryAccessPort (domain)"]
    GuestRegisterBank["GuestRegisterBank (domain)"]
    GuestMemoryRange["GuestMemoryRange (domain)"]
    GuestCpuFeatureProfile["GuestCpuFeatureProfile (domain)"]
    HardwareCounterScale["HardwareCounterScale (domain)"]
    DarwinSyscallDispatchResult["DarwinSyscallDispatchResult (application)"]
    ApplySyscallResultToGuestContextUseCase["ApplySyscallResultToGuestContextUseCase (application)"]
    ComputeGuestAbsoluteTimeUseCase["ComputeGuestAbsoluteTimeUseCase (application)"]
    CopyGuestMemoryUseCase["CopyGuestMemoryUseCase (application)"]
    InMemoryGuestExecutionContextAdapter["InMemoryGuestExecutionContextAdapter (infrastructure)"]
    PortableMonotonicHostCounterAdapter["PortableMonotonicHostCounterAdapter (infrastructure)"]
    DirectGuestMemoryAccessAdapter["DirectGuestMemoryAccessAdapter (infrastructure)"]
    PlatformSeamContainer["PlatformSeamContainer (composition)"]
    SoftwareTaggedPointerMaskingPolicy --> TaggedPointerMaskingPolicy
    PassthroughTaggedPointerMaskingPolicy --> TaggedPointerMaskingPolicy
    GuestExecutionContextPort --> GuestRegisterBank
    ApplySyscallResultToGuestContextUseCase --> GuestExecutionContextPort
    ApplySyscallResultToGuestContextUseCase --> DarwinSyscallDispatchResult
    ComputeGuestAbsoluteTimeUseCase --> HostCounterPort
    ComputeGuestAbsoluteTimeUseCase --> HardwareCounterScale
    CopyGuestMemoryUseCase --> GuestMemoryRange
    CopyGuestMemoryUseCase --> TaggedPointerMaskingPolicy
    CopyGuestMemoryUseCase --> GuestMemoryAccessPort
    InMemoryGuestExecutionContextAdapter --> GuestExecutionContextPort
    InMemoryGuestExecutionContextAdapter --> GuestRegisterBank
    PortableMonotonicHostCounterAdapter --> HostCounterPort
    DirectGuestMemoryAccessAdapter --> GuestMemoryAccessPort
    PlatformSeamContainer --> GuestCpuFeatureProfile
    PlatformSeamContainer --> GuestMemoryRange
    PlatformSeamContainer --> SoftwareTaggedPointerMaskingPolicy
    PlatformSeamContainer --> PassthroughTaggedPointerMaskingPolicy
    PlatformSeamContainer --> PortableMonotonicHostCounterAdapter
    PlatformSeamContainer --> DirectGuestMemoryAccessAdapter
    PlatformSeamContainer --> ApplySyscallResultToGuestContextUseCase
    PlatformSeamContainer --> ComputeGuestAbsoluteTimeUseCase
    PlatformSeamContainer --> CopyGuestMemoryUseCase
```

## 4. Inside-Out File & Full-Class Schedule (1 Class/Interface = 1 File, Zero Shorthand)

| Order | Layer | Symbol (Full Name) | File Path | Single Responsibility (SRP) | Injected Ports / Dependencies |
|---|---|---|---|---|---|
| 1 | `domain` | `TaggedPointerMaskingPolicy` | `kernel/platform/domain/policies/tagged_pointer_masking_policy.hpp` | Define the Open/Closed strategy contract for normalizing guest data addresses under Arm64 Top-Byte Ignore semantics. | *(none — pure)* |
| 2 | `domain` | `SoftwareTaggedPointerMaskingPolicy` | `kernel/platform/domain/policies/software_tagged_pointer_masking_policy.hpp` | Strip top-byte tag bits [63:56] in software for x86_64 hosts without Intel LAM or AMD UAI. | `TaggedPointerMaskingPolicy` |
| 3 | `domain` | `PassthroughTaggedPointerMaskingPolicy` | `kernel/platform/domain/policies/passthrough_tagged_pointer_masking_policy.hpp` | Pass guest addresses through unchanged when hardware Arm64 TBI, Intel LAM, or AMD UAI handles top-byte masking. | `TaggedPointerMaskingPolicy` |
| 4 | `domain` | `GuestExecutionContextPort` | `kernel/platform/domain/ports/guest_execution_context_port.hpp` | Define the narrow platform port for inspecting and mutating guest execution registers and syscall restart snapshots. | `GuestRegisterBank` |
| 5 | `domain` | `HostCounterPort` | `kernel/platform/domain/ports/host_counter_port.hpp` | Define the narrow platform port for reading monotonic host hardware or OS counter ticks and frequency. | *(none — pure)* |
| 6 | `domain` | `GuestMemoryAccessPort` | `kernel/platform/domain/ports/guest_memory_access_port.hpp` | Define the narrow platform port for transferring bytes between host buffers and validated guest virtual addresses. | *(none — pure)* |
| 7 | `domain` | `GuestRegisterBank` | `kernel/platform/domain/value_objects/guest_register_bank.hpp` | Store AArch64 guest general-purpose registers, stack pointer, program counter, condition flags, and thread-pointer registers with bounds-safe accessors. | *(none — pure)* |
| 8 | `domain` | `GuestMemoryRange` | `kernel/platform/domain/value_objects/guest_memory_range.hpp` | Enforce iOS/macOS guest virtual address bounds, 16 KiB guest page alignment, and overflow-safe range membership validation. | *(none — pure)* |
| 9 | `domain` | `GuestCpuFeatureProfile` | `kernel/platform/domain/value_objects/guest_cpu_feature_profile.hpp` | Represent target guest CPU features and TBI hardware mode independently of host AT_HWCAP, deriving Darwin cpu_capabilities64 and fwprep rewrite flags. | *(none — pure)* |
| 10 | `domain` | `HardwareCounterScale` | `kernel/platform/domain/value_objects/hardware_counter_scale.hpp` | Provide Q64.64 fixed-point conversion from arbitrary host monotonic counter frequencies to the 24 MHz Apple A15 timebase and saturating nanoseconds. | *(none — pure)* |
| 11 | `application` | `DarwinSyscallDispatchResult` | `kernel/platform/application/contracts/darwin_syscall_dispatch_result.hpp` | Represent the immutable outcome of a BSD or Mach trap dispatch including errno, dual return registers, and EINTR restart eligibility. | *(none — pure)* |
| 12 | `application` | `ApplySyscallResultToGuestContextUseCase` | `kernel/platform/application/use_cases/apply_syscall_result_to_guest_context_use_case.hpp` | Apply a DarwinSyscallDispatchResult onto a GuestExecutionContextPort following XNU arm64 ABI rules including EINTR restart frame preservation. | `GuestExecutionContextPort`, `DarwinSyscallDispatchResult` |
| 13 | `application` | `ComputeGuestAbsoluteTimeUseCase` | `kernel/platform/application/use_cases/compute_guest_absolute_time_use_case.hpp` | Compute monotonic 24 MHz Apple guest absolute time from HostCounterPort using a validated HardwareCounterScale anchored at boot. | `HostCounterPort`, `HardwareCounterScale` |
| 14 | `application` | `CopyGuestMemoryUseCase` | `kernel/platform/application/use_cases/copy_guest_memory_use_case.hpp` | Normalize tagged guest addresses, validate GuestMemoryRange bounds, and execute copyIn/copyOut via GuestMemoryAccessPort. | `GuestMemoryRange`, `TaggedPointerMaskingPolicy`, `GuestMemoryAccessPort` |
| 15 | `infrastructure` | `InMemoryGuestExecutionContextAdapter` | `kernel/platform/infrastructure/adapters/in_memory_guest_execution_context_adapter.hpp` | Implement GuestExecutionContextPort over an in-memory GuestRegisterBank for host unit tests and x86_64 execution engines. | `GuestExecutionContextPort`, `GuestRegisterBank` |
| 16 | `infrastructure` | `PortableMonotonicHostCounterAdapter` | `kernel/platform/infrastructure/adapters/portable_monotonic_host_counter_adapter.hpp` | Implement HostCounterPort using CNTVCT_EL0/CNTFRQ_EL0 on AArch64 and std::chrono::steady_clock nanoseconds on x86_64/portable hosts. | `HostCounterPort` |
| 17 | `infrastructure` | `DirectGuestMemoryAccessAdapter` | `kernel/platform/infrastructure/adapters/direct_guest_memory_access_adapter.hpp` | Implement GuestMemoryAccessPort over a contiguous host-mapped guest backing region with strict offset validation. | `GuestMemoryAccessPort` |
| 18 | `composition` | `PlatformSeamContainer` | `kernel/platform/composition/platform_seam_container.hpp` | Assemble concrete platform adapters, Hybrid TBI policy selection from GuestCpuFeatureProfile, and platform application use cases. | `GuestCpuFeatureProfile`, `GuestMemoryRange`, `SoftwareTaggedPointerMaskingPolicy`, `PassthroughTaggedPointerMaskingPolicy`, `PortableMonotonicHostCounterAdapter`, `DirectGuestMemoryAccessAdapter`, `ApplySyscallResultToGuestContextUseCase`, `ComputeGuestAbsoluteTimeUseCase`, `CopyGuestMemoryUseCase` |

## 5. Multi-Layer Verification Matrix

| Target Symbol | Test File | Planned Test Cases |
|---|---|---|
| `TaggedPointerMaskingPolicy` | `tests/host/platform/unit/domain/tagged_pointer_masking_policy_test.cpp` | • `shouldStripTopByteTagBitsInSoftwarePolicy`<br>• `shouldPreserveAddressUnchangedInHardwarePassthroughPolicy` |
| `SoftwareTaggedPointerMaskingPolicy` | `tests/host/platform/unit/domain/tagged_pointer_masking_policy_test.cpp` | • `shouldStripTopByteTagBitsInSoftwarePolicy` |
| `PassthroughTaggedPointerMaskingPolicy` | `tests/host/platform/unit/domain/tagged_pointer_masking_policy_test.cpp` | • `shouldPreserveAddressUnchangedInHardwarePassthroughPolicy` |
| `GuestExecutionContextPort` | `tests/host/platform/integration/infrastructure/in_memory_guest_execution_context_adapter_test.cpp` | • `shouldReadWriteRegistersAndRecordRestartFrame` |
| `HostCounterPort` | `tests/host/platform/integration/infrastructure/portable_monotonic_host_counter_adapter_test.cpp` | • `shouldReportPositiveFrequencyAndNonDecreasingTicks` |
| `GuestMemoryAccessPort` | `tests/host/platform/integration/infrastructure/direct_guest_memory_access_adapter_test.cpp` | • `shouldReadAndWriteMappedGuestRegionAccurately` |
| `GuestRegisterBank` | `tests/host/platform/unit/domain/guest_register_bank_test.cpp` | • `shouldReadAndWriteAllGeneralRegistersWithinBounds`<br>• `shouldIgnoreOutOfRangeRegisterIndicesSafely`<br>• `shouldToggleCarryFlagBit29WithoutMutatingOtherProcessorStateBits` |
| `GuestMemoryRange` | `tests/host/platform/unit/domain/guest_memory_range_test.cpp` | • `shouldValidateDefaultIosAndMacOsAddressRanges`<br>• `shouldRejectOverflowingRangesNearUint64Max`<br>• `shouldRoundAddressesTo16KiBGuestPageBoundaries` |
| `GuestCpuFeatureProfile` | `tests/host/platform/unit/domain/guest_cpu_feature_profile_test.cpp` | • `shouldSelectSoftwareTbiMaskingWhenHybridX86HostLacksHardwareLamOrUai`<br>• `shouldSelectHardwarePassthroughWhenHybridX86HostSupportsLamOrUai`<br>• `shouldComputeAccurateDarwinCpuCapabilities64Bitmask` |
| `HardwareCounterScale` | `tests/host/platform/unit/domain/hardware_counter_scale_test.cpp` | • `shouldScaleOneGHzHostCounterTo24MHzAppleTimebaseAccurately`<br>• `shouldRejectZeroHostFrequencyWithoutDivisionByZero`<br>• `shouldSaturateNanosecondsAtUint64MaxOnExtremeDeadlines` |
| `DarwinSyscallDispatchResult` | `tests/host/platform/unit/application/apply_syscall_result_to_guest_context_use_case_test.cpp` | • `shouldApplyBsdSuccessClearingCarryAndWritingX0AndX1` |
| `ApplySyscallResultToGuestContextUseCase` | `tests/host/platform/unit/application/apply_syscall_result_to_guest_context_use_case_test.cpp` | • `shouldApplyBsdSuccessClearingCarryAndWritingX0AndX1`<br>• `shouldSetCarryFlagAndRecordRestartFrameOnRestartableEintr`<br>• `shouldWriteMachReturnCodeToX0WithoutMutatingCarryFlag` |
| `ComputeGuestAbsoluteTimeUseCase` | `tests/host/platform/unit/application/compute_guest_absolute_time_use_case_test.cpp` | • `shouldReturnBaseFrequencyAtBootAndAdvanceProportionally`<br>• `shouldGuardAgainstBackwardCounterDriftWithoutUnderflow` |
| `CopyGuestMemoryUseCase` | `tests/host/platform/unit/application/copy_guest_memory_use_case_test.cpp` | • `shouldStripTopByteTagAndCopyBytesWithinGuestRange`<br>• `shouldRejectOutOfRangeOrOverflowingGuestAddresses`<br>• `shouldAllowZeroLengthCopyInsideValidGuestRange` |
| `InMemoryGuestExecutionContextAdapter` | `tests/host/platform/integration/infrastructure/in_memory_guest_execution_context_adapter_test.cpp` | • `shouldReadWriteRegistersAndRecordRestartFrame` |
| `PortableMonotonicHostCounterAdapter` | `tests/host/platform/integration/infrastructure/portable_monotonic_host_counter_adapter_test.cpp` | • `shouldReportPositiveFrequencyAndNonDecreasingTicks` |
| `DirectGuestMemoryAccessAdapter` | `tests/host/platform/integration/infrastructure/direct_guest_memory_access_adapter_test.cpp` | • `shouldReadAndWriteMappedGuestRegionAccurately`<br>• `shouldRejectAccessOutsideBackedWindow` |
| `PlatformSeamContainer` | `tests/host/platform/integration/composition/platform_seam_container_test.cpp` | • `shouldWireSoftwareTbiPolicyWhenProfileRequiresSoftwareMasking`<br>• `shouldWirePassthroughTbiPolicyWhenProfileHasHardwareTbiSupport`<br>• `shouldExecuteEndToEndTimebaseAndMemoryCopyThroughContainer` |
