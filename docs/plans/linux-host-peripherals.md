# Linux host peripherals and ARM translation plan

**English** | [Tiếng Việt](linux-host-peripherals.vi.md)

## Accepted requirements

Keep the current guest resolution. Forward host-connected keyboard, mouse,
camera and microphone independently; Bluetooth is a separate connection path.
Location defaults to Linux's location service, with an explicit manual override
in the viewer outside the guest. This supersedes the earlier manual-only answer.
Location and media sharing require an explicit connect action and a visible stop
action. No coordinates are persisted or included in request logs.

## Inventory and constraints

The development host exposes NetworkManager, BlueZ and GeoClue on its system
bus. Ethernet is connected, Wi-Fi is disconnected, and a Bluetooth controller
exists. GeoClue currently reports available accuracy zero; this is not a valid
position. PipeWire exposes audio sources; no `/dev/videoN` camera was found.
These are discovery results, not guest peripheral acceptance results.

Existing L3 contracts must be reused: panel HID records for keyboard/mouse,
`IDWF`/`IDWS` for wireless state/scans, `IDLC` on the battery link for location.
The battery link needs an initial `IDBT` record. Preserve the launcher's existing
desktop AC battery policy explicitly; do not present it as measured host battery.
Guest CoreLocation additionally requires the entitled `idroid-location` daemon
registered through fwprep. A successful socket write alone does not prove that
an app receives location.

The current Bluetooth backend and microphone endpoint contain phone identity
guards. Do not remove these without firmware evidence for the running iPad.
Camera preparation already recognizes the iPad J310 profile. Camera and audio
provider artifacts need source/protocol verification before local installation.
Never commit firmware or prepared runtime assets.

## Architecture before implementation

Dependency direction: HTTP/browser composition → application service → domain
ports/value objects. Linux D-Bus and Unix socket adapters implement these ports.
Adapters never reach into ikernel shared memory. No OS SDK imports in domain or
application code. One primary class per source file.

```text
docker/idroid_web_panel/
  location_fix.py                    LocationFix (domain value)
  location_source.py                 LocationSource (source port)
  location_sink.py                   LocationSink (delivery port)
  location_service.py                LocationService (application state machine)
  geoclue_location_source.py         GeoClueLocationSource (persistent D-Bus adapter)
  battery_location_sink.py           BatteryLocationSink (IDBT/IDLC adapter)
  page.html                         external source/manual/stop controls
docker/web-panel.py                  composition, loopback HTTP boundary
tools/linux_x86/linux_session.py     owned viewer/guest launch configuration
scripts/idroid-x86                   existing kernel socket argument composition
```

The package is intentionally flat to retain the existing atomic runtime staging
contract. Later HID/media/radio adapters use the same separation, with their own
ports and services; they do not become methods on LocationService.

Location contracts: WGS84 latitude [-90,90], longitude [-180,180], finite positive
horizontal accuracy in metres, finite signed 64-bit positive CLOCK_BOOTTIME
timestamp. Optional altitude is unknown when not supplied. Reject booleans as
numbers. Linux fixes preserve measurement age; do not refresh a cached fix's
timestamp on each poll. Reject stale fixes (over 30 seconds), invalid accuracy
and future clock skew above 5 seconds. Manual fixes are explicitly labelled and
timestamped only when applied. No silent IP-geolocation fallback.

States: off → Linux waiting/permission denied/no fix/sharing; off → manual
sharing; either source → off. A source change increments a generation so late
D-Bus results cannot publish after stop or manual override. Socket failures are
reported and retried with bounded I/O; no unbounded frame/control queues. Stopping
sharing stops new reports; the guest's last fix remains and ages under the
existing contract. It cannot be erased through a nonexistent clear record.

Host management APIs are opt-in, available only for loopback listeners and
loopback literal Host headers, with existing same-origin JSON checks. Remote
Docker viewing must not gain host sensor access. GeoClue authorization remains
Linux policy; never edit its allowlist or impersonate another application.

## Delivery order and test matrix

1. Location: domain, GeoClue and IDLC adapters, explicit viewer controls and
   session wiring. Tests cover invalid/NaN/bool/range inputs, timestamp aging,
   source-switch races, stop, unavailable service, exact 40/48-byte records,
   reconnect, same-user socket peer, disabled/remote HTTP denial and staged imports.
2. Keyboard/mouse: focused browser capture, physical HID usages, release on blur,
   detach/reconnect and input ownership; visible cursor, wheel and modifiers.
   Retain Home/Wake; move page, volume and Control Center shortcuts to More.
3. Host Wi-Fi/Bluetooth: truthful separate inventory, explicit Linux management,
   wireless report/scan bridge. Do not call Ethernet Wi-Fi or claim that a guest
   join/pair command exists when its link does not implement one.
4. Camera/microphone: opt-in bounded capture and teardown, original synthetic
   protocol fixtures, plugin/device readiness checks. Real camera acceptance is
   blocked until hardware exists. Validate iPad microphone compatibility first.
5. Guest acceptance: coordinate an idle window before restart or injected input;
   verify CoreLocation permission and source switching, HID, camera and recording
   independently. Record unsupported/untested paths explicitly in both handoffs.

## ARM → x86 feasibility research

The project already uses ARM64 → x86 dynamic translation through QEMU's Linux
user substrate. Its documented syscall/signal/thread support is part of the
runtime contract; replacing only instruction decoding is insufficient.
[QEMU user-mode documentation](https://www.qemu.org/docs/master/user/main.html).

| Candidate | Assessment |
| --- | --- |
| [Dynarmic snapshot](https://github.com/Gamer64ytb/dynarmic) | ARMv8 JIT with x86-64 backend and a permissive core license; CPU prototype candidate, not a complete Linux process runtime. Audit pinned source/dependency licenses and test ISA coverage first. This linked fork is not evidence of upstream maintenance. |
| [Arm2x86](https://github.com/gbfdhenr/Arm2x86) | Claims the desired direction. Build correctness, coverage, performance and actual license remain unverified; README performance claims are not measurements for iDroid. |
| [Unicorn](https://github.com/unicorn-engine/unicorn) | CPU framework rather than a complete replacement Linux substrate; license compatibility requires a per-component audit before integration. |
| [Box64](https://github.com/ptitSeb/box64), [FEX](https://github.com/FEX-Emu/FEX) | Translate x86 guests toward ARM hosts: opposite direction, useful design references rather than drop-in implementations. |

A new DBT is feasible as a separate research project. First prototype behind L0,
retaining QEMU as baseline. Acceptance must cover Linux ABI, full SIMD/FP,
atomics/memory ordering, counters, tagged pointers/large virtual address ranges,
fork/clone/exec, signals, executable-memory invalidation and shared memory. Run
the existing translation and Mach-O smoke suites before matched Settings/Files
launch, animation and RAM measurements. No production replacement or speedup is
claimed by this research. No third-party code has been imported.

GeoClue client ownership and source semantics follow its
[client API](https://www.freedesktop.org/software/geoclue/docs/gdbus-org.freedesktop.GeoClue2.Client.html).

## Operating the implemented location feature

Sharing still starts off. Install GeoClue and python3-dbus; the dedicated desktop
identity is `tools/linux_x86/idroid-linux.desktop`. Install this identity under
`~/.local/share/applications/`, and stage/register the iDroid location helper
through fwprep before claiming app delivery. Start a session with:

```sh
./scripts/idroid-x86 session start --root /path/to/root --gpu --host-location
```

Open Location beneath the screen, select Linux system or Manual coordinates,
and Connect location. Stop sharing stops reports; it does not erase an existing
guest simulation. These controls do not change Linux's global privacy setting.
For the current deployment the user separately approved enabling Linux Location
Services. The adapter now opens but Linux has no fix. Manual acceptance used
original synthetic coordinates in an isolated transport, not the active guest.
