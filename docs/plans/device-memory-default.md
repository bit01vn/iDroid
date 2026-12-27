# Device RAM default

The iPad14,1 root currently inherits WSL physical RAM through independent
sysctl and Mach helpers. Use the known 4 GiB capacity of iPad mini 6 for
iPad14,1 and iPad14,2. Source is EveryMac's iPad mini 6 specifications:
https://everymac.com/systems/apple/ipad/specs/apple-ipad-mini-6th-gen-2021-a2567-wifi-only-specs.html

Add a pure model-to-memory policy in `kernel/device_memory.h` and a shared
`identity::physical_memory_bytes()` entrypoint. sysctl and Mach call that
entrypoint. Unknown models retain the existing host-RAM behavior. Host pressure
sampling stays based on real host memory, since translated processes also use
host memory for code and runtime data. This sets advertised hardware capacity,
not a cgroup limit or a measured total guest footprint.

Tests cover Wi-Fi/cellular models, exact match, unknown models, and a host
smaller than the advertised device. A linked identity fixture uses a synthetic
identity file to verify the selected profile. Compile both consumers for ARM64
and run firmware-free tests in WSL. Do not infer AttributeGraph is repaired
from a RAM-reporting change. Applying a kernel binary to the live guest requires
a separate restart; no deployment claim is made before a permitted live test.

## Verification

The host-capacity-only policy failed the profile test before the change. The
updated policy passes model matching, 2 GiB host / 4 GiB device separation,
unknown-model fallback, and VM occupancy scaling with overflow saturation.
The existing identity test now verifies a synthetic iPad14,1 root selects 4 GiB.

`devicememorymachtest.cpp` calls the production Mach helpers with controlled
meminfo. A static ARM64 build ran through QEMU user-mode on WSL and printed
`DEVICE_MEMORY_MACH_API_OK bytes=4294967296`. This checks HOST_BASIC_INFO and
HOST_VM_INFO64 occupancy for the new profile without loading firmware.
The local identity suite passed and the full ARM64 ikernel build completed.
The six pressure-policy regressions also passed. New files and identity.cpp
passed strict CodingPlan audits. The compiler still emits the existing
identity display-mode snprintf truncation warning.

VM occupancy uses the host ratios scaled to the advertised capacity. This is
a compatibility model, not a measurement of guest-only allocation. Real host
pressure remains the safety signal; no 4 GiB aggregate cgroup cap was applied.

Live observation saved to `build/device-memory/live-observation.json` records
six AttributeGraph precondition failures, including DynamicLayoutComputer in
Preferences as well as widget failures. Viewer 8081 remains connected with
1488×2266 frames. No cause linking those failures to RAM size has been proven.

The new kernel is built at `build/linux-arm64/ikernel`; it has not been loaded
into the running firmware session. The current firmware boot route disables
pointer authentication. No restart through that route was performed, so the
4 GiB report and priority-policy changes remain unverified in a live iPadOS boot.
