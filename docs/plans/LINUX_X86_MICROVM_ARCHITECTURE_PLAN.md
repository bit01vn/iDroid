# Architecture & SOLID Implementation Plan — `IdroidLinuxX86MicroVmModule`

- **Language / Stack:** `python`
- **Architecture Pattern:** `clean-hexagonal`
- **Source Root:** `tools/linux_x86` | **Test Root:** `tests/host/linux_x86`

## 1. Requirement Decomposition & Domain Invariants

**Summary:** Provide a clean SOLID Linux x86_64 orchestrator that builds deterministic qemu-system-aarch64 MicroVM launch commands compliant with iDroid substrate contracts (S1-S14, S13 block-backed rootfs, TCP port forwarding for panel/audio/GPU links) and evaluates p0probe substrate conformance output.

### Functional Requirements
- FR-01: Validate MicroVM CPU, memory, and TCP port forwarding configurations with strict domain invariants before invoking QEMU.
- FR-02: Build deterministic qemu-system-aarch64 command-line arguments targeting -M virt, -accel tcg,thread=multi, virtio-blk root disk (S13), and user-mode TCP hostfwd for panel, audio, and GPU links.
- FR-03: Parse p0probe stdout into a structured SubstrateProbeEvaluationReport verifying LSE atomics, CNTVCT_EL0, 8..64 GiB and 0x180000000 reservations, memfd+futex across fork, and seccomp instruction-pointer trap.
- FR-04: Provide a CLI entrypoint supporting dry-run inspection, probe evaluation, and MicroVM execution.

### Domain Invariants (Never Violated)
- INV-01: MicroVmResourceProfile enforces cpu_count in [1, 64], memory_megabytes >= 2048, and unique ports in [1024, 65535].
- INV-02: MicroVmImageBundle requires non-empty kernel_image_path and rootfs_disk_image_path (block device required by substrate clause S13).
- INV-03: SubstrateProbeEvaluationReport marks substrate_compliant=True only when every mandatory clause check (LSE, memory reservations, memfd+futex, seccomp trap) succeeds.

### Edge Cases & Failure Modes
- Colliding TCP ports between panel, audio, and GPU links must raise InvalidMicroVmConfigurationException.
- Memory below 2048 MiB or CPU count outside [1, 64] must be rejected immediately in MicroVmResourceProfile.
- Truncated or failed p0probe output (e.g., seccomp trapped=0 or SIGILL on LSE cas) must list exact failed clauses.

### Non-Functional Constraints
- NFR-01: Zero third-party Python dependencies (standard library only, Python 3.11+).
- NFR-02: Strict Clean Architecture layer separation passing audit_solid_and_completeness.py --strict --fail-on-warn with 0 errors and 0 warnings.
- NFR-03: Every source file carries SPDX-License-Identifier: GPL-3.0-or-later.

## 2. Clarification Gate Status
- **Gate Status:** `CLEAR (0 unresolved ambiguities)`

| Clarified Question | Locked Engineering Decision | Impacted Units |
|---|---|---|
| MicroVM architecture for Linux x86_64? | qemu-system-aarch64 with multi-threaded TCG, block-backed rootfs (S13), and TCP hostfwd for panel/audio/GPU links (Clause G5). | `MicroVmResourceProfile`, `BuildQemuArm64MicroVmCommandUseCase`, `QemuSystemAarch64CommandBuilderAdapter` |

## 3. SOLID Component & Dependency Graph

```mermaid
flowchart TD
    InvalidMicroVmConfigurationException["InvalidMicroVmConfigurationException (domain)"]
    MicroVmCommandBuilderPort["MicroVmCommandBuilderPort (domain)"]
    SubstrateProbeReportParserPort["SubstrateProbeReportParserPort (domain)"]
    MicroVmResourceProfile["MicroVmResourceProfile (domain)"]
    MicroVmImageBundle["MicroVmImageBundle (domain)"]
    QemuCommandSpecification["QemuCommandSpecification (domain)"]
    SubstrateProbeEvaluationReport["SubstrateProbeEvaluationReport (domain)"]
    BuildQemuArm64MicroVmCommandUseCase["BuildQemuArm64MicroVmCommandUseCase (application)"]
    EvaluateSubstrateProbeOutputUseCase["EvaluateSubstrateProbeOutputUseCase (application)"]
    QemuSystemAarch64CommandBuilderAdapter["QemuSystemAarch64CommandBuilderAdapter (infrastructure)"]
    P0ProbeStdoutParserAdapter["P0ProbeStdoutParserAdapter (infrastructure)"]
    LinuxX86MicroVmCliController["LinuxX86MicroVmCliController (presentation)"]
    LinuxX86MicroVmContainer["LinuxX86MicroVmContainer (composition)"]
    MicroVmCommandBuilderPort --> MicroVmResourceProfile
    MicroVmCommandBuilderPort --> MicroVmImageBundle
    MicroVmCommandBuilderPort --> QemuCommandSpecification
    SubstrateProbeReportParserPort --> SubstrateProbeEvaluationReport
    MicroVmResourceProfile --> InvalidMicroVmConfigurationException
    MicroVmImageBundle --> InvalidMicroVmConfigurationException
    BuildQemuArm64MicroVmCommandUseCase --> MicroVmCommandBuilderPort
    BuildQemuArm64MicroVmCommandUseCase --> MicroVmResourceProfile
    BuildQemuArm64MicroVmCommandUseCase --> MicroVmImageBundle
    BuildQemuArm64MicroVmCommandUseCase --> QemuCommandSpecification
    EvaluateSubstrateProbeOutputUseCase --> SubstrateProbeReportParserPort
    EvaluateSubstrateProbeOutputUseCase --> SubstrateProbeEvaluationReport
    QemuSystemAarch64CommandBuilderAdapter --> MicroVmCommandBuilderPort
    QemuSystemAarch64CommandBuilderAdapter --> MicroVmResourceProfile
    QemuSystemAarch64CommandBuilderAdapter --> MicroVmImageBundle
    QemuSystemAarch64CommandBuilderAdapter --> QemuCommandSpecification
    P0ProbeStdoutParserAdapter --> SubstrateProbeReportParserPort
    P0ProbeStdoutParserAdapter --> SubstrateProbeEvaluationReport
    LinuxX86MicroVmCliController --> BuildQemuArm64MicroVmCommandUseCase
    LinuxX86MicroVmCliController --> EvaluateSubstrateProbeOutputUseCase
    LinuxX86MicroVmCliController --> MicroVmResourceProfile
    LinuxX86MicroVmCliController --> MicroVmImageBundle
    LinuxX86MicroVmContainer --> QemuSystemAarch64CommandBuilderAdapter
    LinuxX86MicroVmContainer --> P0ProbeStdoutParserAdapter
    LinuxX86MicroVmContainer --> BuildQemuArm64MicroVmCommandUseCase
    LinuxX86MicroVmContainer --> EvaluateSubstrateProbeOutputUseCase
    LinuxX86MicroVmContainer --> LinuxX86MicroVmCliController
```

## 4. Inside-Out File & Full-Class Schedule (1 Class/Interface = 1 File, Zero Shorthand)

| Order | Layer | Symbol (Full Name) | File Path | Single Responsibility (SRP) | Injected Ports / Dependencies |
|---|---|---|---|---|---|
| 1 | `domain` | `InvalidMicroVmConfigurationException` | `tools/linux_x86/domain/exceptions/invalid_micro_vm_configuration_exception.py` | Represent domain validation failures for illegal MicroVM resource profiles or image bundles. | *(none — pure)* |
| 2 | `domain` | `MicroVmCommandBuilderPort` | `tools/linux_x86/domain/ports/micro_vm_command_builder_port.py` | Define the narrow port for assembling a QemuCommandSpecification from resource profile and image bundle. | `MicroVmResourceProfile`, `MicroVmImageBundle`, `QemuCommandSpecification` |
| 3 | `domain` | `SubstrateProbeReportParserPort` | `tools/linux_x86/domain/ports/substrate_probe_report_parser_port.py` | Define the narrow port for parsing raw p0probe stdout text into a SubstrateProbeEvaluationReport. | `SubstrateProbeEvaluationReport` |
| 4 | `domain` | `MicroVmResourceProfile` | `tools/linux_x86/domain/value_objects/micro_vm_resource_profile.py` | Enforce immutable CPU, RAM, QEMU CPU model, and non-colliding TCP port invariants for the ARM64 MicroVM. | `InvalidMicroVmConfigurationException` |
| 5 | `domain` | `MicroVmImageBundle` | `tools/linux_x86/domain/value_objects/micro_vm_image_bundle.py` | Represent validated kernel, optional initrd, and block-backed rootfs image paths required by substrate clause S13. | `InvalidMicroVmConfigurationException` |
| 6 | `domain` | `QemuCommandSpecification` | `tools/linux_x86/domain/value_objects/qemu_command_specification.py` | Hold the immutable QEMU argv tuple and formatted shell command representation. | *(none — pure)* |
| 7 | `domain` | `SubstrateProbeEvaluationReport` | `tools/linux_x86/domain/value_objects/substrate_probe_evaluation_report.py` | Represent structured clause-by-clause pass/fail evaluation results from spikes/p0probe. | *(none — pure)* |
| 8 | `application` | `BuildQemuArm64MicroVmCommandUseCase` | `tools/linux_x86/application/use_cases/build_qemu_arm64_micro_vm_command_use_case.py` | Validate resource profile and image bundle invariants and delegate command generation to MicroVmCommandBuilderPort. | `MicroVmCommandBuilderPort`, `MicroVmResourceProfile`, `MicroVmImageBundle`, `QemuCommandSpecification` |
| 9 | `application` | `EvaluateSubstrateProbeOutputUseCase` | `tools/linux_x86/application/use_cases/evaluate_substrate_probe_output_use_case.py` | Evaluate raw p0probe output through SubstrateProbeReportParserPort and return a validated conformance report. | `SubstrateProbeReportParserPort`, `SubstrateProbeEvaluationReport` |
| 10 | `infrastructure` | `QemuSystemAarch64CommandBuilderAdapter` | `tools/linux_x86/infrastructure/adapters/qemu_system_aarch64_command_builder_adapter.py` | Implement MicroVmCommandBuilderPort emitting qemu-system-aarch64 virt/MTTCG/virtio-blk/hostfwd arguments. | `MicroVmCommandBuilderPort`, `MicroVmResourceProfile`, `MicroVmImageBundle`, `QemuCommandSpecification` |
| 11 | `infrastructure` | `P0ProbeStdoutParserAdapter` | `tools/linux_x86/infrastructure/adapters/p0_probe_stdout_parser_adapter.py` | Implement SubstrateProbeReportParserPort parsing spikes/p0probe stdout into clause booleans. | `SubstrateProbeReportParserPort`, `SubstrateProbeEvaluationReport` |
| 12 | `presentation` | `LinuxX86MicroVmCliController` | `tools/linux_x86/presentation/controllers/linux_x86_micro_vm_cli_controller.py` | Parse CLI flags, invoke application use cases, and format human-readable output and exit codes. | `BuildQemuArm64MicroVmCommandUseCase`, `EvaluateSubstrateProbeOutputUseCase`, `MicroVmResourceProfile`, `MicroVmImageBundle` |
| 13 | `composition` | `LinuxX86MicroVmContainer` | `tools/linux_x86/composition/linux_x86_micro_vm_container.py` | Wire concrete QEMU command builder and p0probe parser adapters into application use cases and the CLI controller. | `QemuSystemAarch64CommandBuilderAdapter`, `P0ProbeStdoutParserAdapter`, `BuildQemuArm64MicroVmCommandUseCase`, `EvaluateSubstrateProbeOutputUseCase`, `LinuxX86MicroVmCliController` |

## 5. Multi-Layer Verification Matrix

| Target Symbol | Test File | Planned Test Cases |
|---|---|---|
| `InvalidMicroVmConfigurationException` | `tests/host/linux_x86/unit/domain/test_micro_vm_resource_profile.py` | • `test_should_reject_memory_below_minimum_and_colliding_ports` |
| `MicroVmCommandBuilderPort` | `tests/host/linux_x86/integration/infrastructure/test_qemu_system_aarch64_command_builder_adapter.py` | • `test_should_emit_virt_mttcg_block_and_hostfwd_arguments` |
| `SubstrateProbeReportParserPort` | `tests/host/linux_x86/integration/infrastructure/test_p0_probe_stdout_parser_adapter.py` | • `test_should_parse_compliant_and_non_compliant_p0probe_outputs` |
| `MicroVmResourceProfile` | `tests/host/linux_x86/unit/domain/test_micro_vm_resource_profile.py` | • `test_should_create_valid_default_profile`<br>• `test_should_reject_memory_below_minimum_and_colliding_ports` |
| `MicroVmImageBundle` | `tests/host/linux_x86/unit/domain/test_micro_vm_image_bundle.py` | • `test_should_accept_valid_kernel_and_rootfs_paths`<br>• `test_should_reject_blank_kernel_or_rootfs_paths` |
| `QemuCommandSpecification` | `tests/host/linux_x86/unit/domain/test_qemu_command_specification.py` | • `test_should_format_shell_command_safely` |
| `SubstrateProbeEvaluationReport` | `tests/host/linux_x86/unit/domain/test_substrate_probe_evaluation_report.py` | • `test_should_report_compliant_only_when_all_mandatory_clauses_pass` |
| `BuildQemuArm64MicroVmCommandUseCase` | `tests/host/linux_x86/unit/application/test_build_qemu_arm64_micro_vm_command_use_case.py` | • `test_should_build_command_specification_through_injected_port` |
| `EvaluateSubstrateProbeOutputUseCase` | `tests/host/linux_x86/unit/application/test_evaluate_substrate_probe_output_use_case.py` | • `test_should_delegate_parsing_and_return_compliance_report` |
| `QemuSystemAarch64CommandBuilderAdapter` | `tests/host/linux_x86/integration/infrastructure/test_qemu_system_aarch64_command_builder_adapter.py` | • `test_should_emit_virt_mttcg_block_and_hostfwd_arguments` |
| `P0ProbeStdoutParserAdapter` | `tests/host/linux_x86/integration/infrastructure/test_p0_probe_stdout_parser_adapter.py` | • `test_should_parse_compliant_and_non_compliant_p0probe_outputs` |
| `LinuxX86MicroVmCliController` | `tests/host/linux_x86/integration/presentation/test_linux_x86_micro_vm_cli_controller.py` | • `test_should_render_qemu_command_in_dry_run_mode`<br>• `test_should_evaluate_probe_file_and_return_zero_on_pass` |
| `LinuxX86MicroVmContainer` | `tests/host/linux_x86/integration/composition/test_linux_x86_micro_vm_container.py` | • `test_should_resolve_complete_cli_controller_and_execute_dry_run` |
