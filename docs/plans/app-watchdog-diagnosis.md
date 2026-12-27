# Application launch watchdog diagnosis

Settings guest PID 370 / host 57704 was terminated by RunningBoard using
`terminate_with_payload(0x172, 0xa, 0x8badf00d, 0)`. Apple documents
0x8badf00d as an application responsiveness watchdog termination:
https://developer.apple.com/documentation/xcode/addressing-watchdog-terminations

The current normal log omits the namespace and reason code for external
termination; even `missing` logs only an empty reason string. Preserve the
numeric metadata in a bounded, allocation-free C++ logger called by the
existing syscall path. It must not change permission checks, signal choice,
timeouts, or the returned result. Test the exact metadata with log mask zero.

The diagnostic stack for Preferences PID 328 shows main blocked in BSD515
ulock_wait2 via libdispatch/UIKit initialization. Another thread is waiting
in Mach trap -47 through libxpc, BoardServices and UIKitServices. Image names
were mapped from supplied cache metadata by nearest image start, not full
symbol resolution. This is a blocked initialization chain, not proof of an
unfair-lock implementation error or a specific service failing to reply.

The temporary trace changed only verified logging configuration variables,
after matching the active ELF Build ID. Original values were restored in
finally blocks and verified. No guest protection settings or executable code
were modified. No kernel restart was performed.

## Results and limits

The numeric trace is recorded in
`build/app-readiness/termination-reasons.log`. It proves watchdog termination
for Preferences PID 370. The user-space reason string was empty; the numeric
namespace and code were essential. Earlier Files PID 260 was killed by
RunningBoard, but a numeric watchdog code was not captured for that process.
Do not generalize the Preferences code to every signal-9 termination.

The new C++ logger in `kernel/termination_reason.h` replaces the missing-only
external termination message in `kernel/bsd.cpp`. It always retains caller,
target, namespace, 64-bit code, flags and existing reason string, using the
allocation-free logf path. The test failed before the fix with normal logging
disabled and passed afterward on native x86_64 and static ARM64 under QEMU.
The full Linux ARM64 kernel build completed; script syntax and strict audits
of the new header/test passed. Compiler output includes existing bsd.cpp
format-truncation warnings. Permission checks and kill behavior are unchanged.

The current guest kernel was not replaced. Its boot path disables pointer
authentication, and no restart through that path was performed. The logging
fix is built but not deployed in the live guest. It is not an application
launch fix.

SpringBoard's separate stack shows its main thread in a CoreFoundation-style
Mach receive loop; this does not prove a deadlock. A bounded SpringBoard IPC
trace recorded a UISMutableApplicationInitializationContext response, but its
recipient was not independently resolved to the failing Preferences instance.
Workloop stale-state messages were also observed; stale snapshots can be
legitimate and no debounce-mask modification was justified.

Later attempts to start another Preferences or Files process did not produce
a new process within the bounded observation window. Those attempts provide
no additional application stack or termination evidence. Control Center was
closed through its empty outside region; final viewer 8081 shows Home.

The temporary logging values in launchd, RunningBoard and SpringBoard were
verified restored after all probes. Evidence is under `build/app-readiness/`.
The unresolved task is identifying the service/handshake or scheduling defect
that prevents app initialization. No watchdog suppression, fake replies,
timeouts increase or firmware patch was applied. Normal app opening is not
verified.
