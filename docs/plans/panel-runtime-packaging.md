# Complete panel runtime staging

The runtime stager copies only web-panel.py, although it imports the sibling
idroid_web_panel package and the optional native encoder. LinuxSession still
launches the repository script from /mnt/c. The installed runtime consequently
does not reproduce the viewer that was tested.

Add PanelRuntime in tools/linux_x86/panel_runtime.py to atomically install the
HTTP entrypoint, Python package, HTML resource and optional C++ encoder. It
owns panel assets only. Wire the existing shell stager and LinuxSession panel
command to these paths. Keep repository execution as the fallback when no
complete installed viewer exists. Atomic per-file replacement protects mapped
native libraries from in-place truncation.

Tests stage into temporary directories, run the staged CLI outside the repo,
verify resources and native-library selection, and prove an existing mapping
retains its inode contents during replacement. Existing session tests use fake
translators. Live validation starts only an independent viewer for the already
running guest, with no firmware restart or firmware modifications.

## Verification and live findings

The CLI regression failed with missing `idroid_web_panel/__init__.py` before
the fix. All three installed-runtime tests and eleven session tests now pass.
Strict audits passed for PanelRuntime, LinuxSession and the new packaging test.
An actual-argument regression also reproduced that `--translation-cache-mib 32`
still invoked `-tb-size 16`; the wrapper now respects QEMU_TB_SIZE, retaining
16 MiB when unset. Session metadata records that effective default.

The lifecycle fixtures initially failed to isolate IDROID_X86_RUNTIME_DIR
after the staging feature was introduced. Running them replaced the real
staged translator and helper with test programs. The active guest retained
its old inodes. Restored qemu-aarch64, ikernel and exec-validation-helper
atomically from their ELF build outputs, then added a per-test runtime directory
and a fake fwprep. All three staged SHA-256 values matched their build sources
before and after the isolated tests. Shell staging itself now also uses unique
temporary files and atomic replacement to handle concurrent starts safely.

Only panel assets were deployed for the running guest. Viewer 8081 PID 54113
runs from `/home/bit01/.local/share/idroid-x86/runtime/bin/web-panel.py`, with
`encoder=cpp`; the original viewer 8080 remains active. Initially both a fresh
connection and 8080 showed the Apple boot logo; Home appeared later.

Settings was tapped on Home at normalized (.783,.743). A Preferences process
appeared (host PID 55527, guest PID 249), but the viewer stayed on Home during
the 12-second capture, and RunningBoard subsequently killed it with signal 9.
Files at (.783,.379) similarly produced host PID 55777 / guest PID 260 and was
then killed by RunningBoard with signal 9. No document or setting was changed.
Snapshots are under `build/app-readiness/`. Window rendering/app readiness did
not pass. These kills alone do not prove a watchdog or GPU root cause.

The synthetic 131000-block repeated-code probe measured later passes at
0.291/0.255 s with 16 MiB cache and 0.0076/0.0056 s with 64 MiB. PSS was
42851 versus 59037 KiB. This demonstrates a speed/memory tradeoff for that
workload, not the cause of application failures. The live cache configuration
and default were not changed and the guest was not restarted.
