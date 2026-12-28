# Linux network inheritance and viewer layout

**English** | [Tiếng Việt](linux-network-inheritance.vi.md)

## Accepted scope and evidence

The user chose automatic inheritance of Linux's active network; connection and
Wi-Fi association remain managed in Linux. Do not disconnect Ethernet, change
routes, scan/pair/join networks, or add a guest Wi-Fi picker. Keep resolution.
Separately, move viewer controls and Location beside the guest because the
bottom controls are clipped. Commit each completed feature with Signed-off-by
and update both handoffs.

The host currently has connected Ethernet and disconnected Wi-Fi; host DNS
works. Guest sockets already use Linux networking. The prepared root lacks the
iDroid DNS helper, and its parent has no network-v4 publication. This identifies
missing integration, not proof of the only reason for Maps' offline message.
Guest DNS/HTTPS must be tested separately from host Internet availability.

## Feature 1: side controls

File/class mapping: page.html owns presentation layout only; no transport or
input contract changes. Use a viewport-height two-column layout, independently
scrollable right controls, full-height contained guest image, and a narrow-screen
breakpoint that keeps controls reachable. Buttons, metadata and Location keep
their existing identifiers and handlers. Tests: existing three browser scripts,
actual browser wide/narrow layout geometry, screenshot/inspection. No test that
merely repeats CSS declarations.

## Feature 2: active Ethernet/Wi-Fi Internet inheritance

Dependency direction: composition/CLI → NetworkService → NetworkSource and
NetworkSnapshotSink ports plus immutable NetworkSnapshot. Linux command/file
adapters implement the ports; domain/application never import D-Bus or command
drivers. Files remain flat in the stageable idroid_web_panel package.

| File | Primary class or responsibility |
| --- | --- |
| network_snapshot.py | NetworkSnapshot: effective IPv4 route, transport, resolver snapshot |
| network_source.py | NetworkSource read port |
| network_snapshot_sink.py | NetworkSnapshotSink publication port |
| linux_network_source.py | LinuxNetworkSource: effective route/address plus Linux resolver policy |
| network_snapshot_publisher.py | NetworkSnapshotPublisher: POSIX lease, atomic route/DNS/status files |
| network_service.py | NetworkService: bounded refresh and unavailable/offline distinction |
| file_network_status_reader.py | FileNetworkStatusReader: bounded, freshness-checked viewer status |
| docker/host-network.py | CLI composition and termination cleanup |
| PanelRuntime/LinuxSession | stage entrypoint and own provider lifecycle beside kernel/viewer |
| web-panel.py/page.html | local-only read-only network status and side display |

Reuse the existing network-v4 contract: 16-byte network-order records containing
source, netmask, gateway and flags. Effective-source match is mandatory. Default
bit 0, transport-known bit 2, Wi-Fi bit 1, wired bit 4, and host ifindex in bits
8–31. Unknown/VPN transport must not be labelled Ethernet or Wi-Fi. No fabricated
gateway for direct routes. A route is not Internet validation.

Reuse network-dns and its exclusive POSIX network-dns.lock lease, not flock:
ikernel checks it with F_GETLK. Preserve /etc/resolv.conf policy, including a
systemd-resolved loopback stub; never hardcode a public fallback or bypass a VPN
resolver using a physical adapter's DNS. Avoid rewriting identical snapshots.
Publish an empty snapshot on lost route. Do not remove a lock pathname while
another process can own it. Competing publishers fail rather than overwrite.

The dedicated provider belongs to the session, independent of viewer presence.
Stop it during rollback/stop; preserve kernel/GPU ownership checks. Status is
read-only and loopback-only, contains no SSID/password, and never labels a host
route as verified guest Internet. The guest keeps virtual en0; this is inherited
connectivity, not Wi-Fi hardware passthrough. Install only the iDroid-owned DNS
helper from the authorized local APK, register through fwprep, and do not commit
the binary or prepared firmware.

Test matrix: Ethernet/Wi-Fi/VPN/direct/offline routes; source mismatch; malformed
or timed-out host output; IPv4 byte order/flags; resolver stub and no fallback;
duplicate suppression; atomic writes; competing-process lease and crash release;
service cleanup; stale status; disabled/remote HTTP denial; staged CLI imports;
session startup/rollback/no-viewer paths. Live acceptance: coordinate a quiet
window, verify guest libc DNS and HTTPS independently, observe the real active
transport, and state explicitly if Wi-Fi handover is not physically exercised.

## Operations and verified scope

Linux sessions start the dedicated provider by default, including with web-port=0.
The iDroid DNS helper must be staged and registered with fwprep; install-runtime
only stages host tools. No NAT, root privilege or route replacement is needed
for inherited host sockets. The provider refreshes Linux state every two seconds.

```sh
./scripts/idroid-x86 install-runtime
./scripts/idroid-x86 session start --root /path/to/root --gpu --host-location
# Real Internet probe in a private synthetic root/scratch, leaving the guest alone:
python3 scripts/test-linux-network-guest.py
```

The opt-in probe needs aarch64-linux-gnu-as/objcopy and the built host binaries;
it contacts example.com and is not in the default unit suite. It validates the
resolver bridge/TCP443, not TLS or libc. --no-host-network disables publication
for debugging. Stopped/crashed publishers lose their lease, so stale published
DNS is not accepted as fallback; restart the session to restore the provider.

The present boot verified Ethernet and an example.com page in Safari. Physical
Wi-Fi handover remains untested and managed in Linux. WebKit still crashes with
Google; Maps, independent libc DNS and IPv6-only access are not accepted yet.
Route status is not verified Internet. Sidebar status exposes no SSID/password
and does not modify host connections.
