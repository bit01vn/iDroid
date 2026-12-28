# Linux branch synchronization

**English** | [Tiếng Việt](LINUX_X86_BRANCH.vi.md)

Update both language versions when changing this procedure or its validation results.

## Branch ownership

`linux` is the Linux development branch for `https://github.com/bit01vn/iDroid.git`
(remote `fork`). `origin` remains `https://github.com/tiann/iDroid`.
The upstream default branch is `main`; there is no `master` branch to merge.
Local `main` was fast-forwarded to upstream `e3aeb396eed1347de1facd94cec3c09043c2ce0e`.
The Linux checkpoint is `port/linux-x86` at `5f41acb8`.

The synchronization merges 23 upstream commits into the existing 43-commit Linux
history with a merge commit. It does not rebase Linux work or publish changes to
`main`. Merge commit `a2d7e95c` was published successfully to `fork/linux`; local `linux`
tracks `fork/linux`. The fork's `main` was not pushed or modified by this work.

## Conflict resolutions and compatibility

- Retain Linux syscall-dispatch setup and register adapters alongside upstream
  launchdhook injection and pthread cancellation. Cancellation suppresses syscall
  restart when the new atomic cancellation state requests it.
- Guard all Android native-window/AHB setup in GPU-host with `__ANDROID__`.
  Retain upstream GPU shared-pool and shared-memory RPC changes.
- Accept upstream deletion of the old installer package client/header and its host
  test during daemon consolidation; Linux had only line-ending changes there.
- Apply upstream Metal patches before the Linux restricted dual-source patch.
  Runtime cache version is **2719**, following upstream's new 2718, to prevent reuse
  of shaders cached without the Linux translation behavior. The exported series has
  103 patches. Both GPU series were applied and checked in fresh ignored clones;
  existing `work/src/` checkouts, including dirty vendor work, were preserved.
- Restore exact upstream bytes for 1390 files differing only by CRLF/LF, and use
  upstream LF in 33 shared files with substantive merged changes. This removes
  historical line-ending noise while retaining Linux behavior and file modes.

Two stale fixtures failed before correction: the host-wrapper executable order
omitted five existing Linux tests, and the cache test rejected the existing iPad
CPU app overlay. The former now retains strict ordering/exit/marker checks with
those executables included. The latter checks exact iPad overlay output and a
corrupt app-cache case, including stale-overlay removal and recovery.

## Validation at the merge checkpoint (`a2d7e95c`)

- Cross-built ARM64 ikernel successfully in `build/sync-main/kernel`.
- Ran the new binary through `scripts/idroid-x86 smoke`: `IDROID_HOST_KERNEL_MACHO_OK`.
- 14/14 native platform tests and the new pthread cancellation test passed.
- 121 Python tests and both Node viewer scripts passed.
- Full fwprep Go tests, `go vet`, and host build passed.
- Metal2Vulkan runtime floor tests: 58 passed with the merged patch series/cache 2719.
- Both GPU source-series consistency checks passed after final export.
- Linux GPU-host syntax check passed with Clang against the merged headers.
- CodingPlan strict audit passed for the two corrected fixture files.

The results and limitations in this section describe the merge checkpoint.
For subsequent fixes, deployed binaries, and live tests, see
[the latest handoff](LINUX_X86_HANDOFF.md).

GCC with `-Werror` reports `class-memaccess` at the new upstream
`kernel/gpu_shm_rpc.h` header initialization; the default g++ GPU-host build is
therefore not verified green. The pthread cancellation fixture also needs Clang
for its ignored fortified `write` result with these warning settings. These are
compiler checks, not evidence of a live guest failure. A complete rebuilt Rust
GPU library/GPU-host deployment, Android APK, and iOS daemon build were not done.
No iOS SDK is available on this host. Three previously recorded surface-suite
failures remain outside the floor-test result above.

The active guest was not restarted or deployed with the merged binaries. Earlier
Home/app-closing measurements describe the pre-merge runtime and cannot establish
post-merge smoothness or Settings watchdog behavior. Raw logs, firmware and build
outputs remain ignored under `build/sync-main/`.

## Future synchronization

```sh
git switch main
git fetch origin
git merge --ff-only origin/main
git switch linux
git merge --no-ff main
# Resolve conflicts, build/test, and update both LINUX_X86_HANDOFF versions.
# Every commit requires git commit -s.
git push fork linux:linux
```

After first publication, `linux` should track `fork/linux`. Fetch and merge
upstream `main` explicitly; do not configure Linux pulls to track `main`, and do
not force-push either branch. GPU patch changes must follow `gpu/README.md`:
commit on an isolated `idroid` source branch, autosquash fixups, then export via
`scripts/gpu-sources.sh save`.
