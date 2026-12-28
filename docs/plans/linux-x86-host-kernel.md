# Linux x86_64 on the host kernel

The first milestone is an iOS `launchd` boot with logs and guest tests on Linux x86_64,
including Ubuntu under WSL 2. ARM64 instructions run through a user-mode translator.
Linux processes, files and networking use the current Linux kernel. On Windows that
kernel is WSL 2's kernel. The iDroid path starts no additional ARM64 VM.

## Repository review

| Component | Finding |
| --- | --- |
| `IDROID_TARGET=local` | Already runs single programs and tests on native ARM64 Linux. The target rejects x86_64 and the test scripts stage the Android build. |
| `tools/linux_x86` | Its CLI generates a QEMU system-mode command or parses a substrate report. It has no user-mode boot path. |
| `kernel/signals.cpp` | The Darwin trap depends on the ARM64 syscall PC and a writable ARM64 signal frame. QEMU user-mode executes Linux syscalls in the x86_64 translator, so the native ARM64 instruction-pointer filter cannot route them. |
| `kernel/proc.cpp` | Spawn validation uses `clone(CLONE_VM \| CLONE_VFORK)` and reads the child's result from a request on the parent's stack. Current QEMU Linux-user reduces this flag combination to fork, which cannot satisfy this contract. |

## Implementation order

1. Verify guest syscall routing before connecting it to the kernel. The translator must
   deliver a Darwin `svc` to `SIGSYS` with the return PC and registers intact. The handler
   changes x0 and the guest resumes with that value. Ordinary Linux syscalls continue.
2. Configure syscall routing at every guest thread's entry point and verify it in
   new threads and forked processes. Reuse the existing Darwin trap dispatcher and
   ABI tests. Select the translated route with `--syscall-user-dispatch`. The default
   route uses seccomp with TSYNC.
3. Verify process creation before boot. The translator must preserve the shared request
   used by spawn validation, or the translated substrate must supply an equivalent
   validation operation with an explicit result channel.
4. Run a single guest program with logs, then boot `/sbin/launchd` from a root prepared
   by `fwprep`. Verify guest syscalls, process creation, IPC and startup logs before
   connecting display and input. On WSL 2, put the prepared root and Data volume on
   the distribution's Linux filesystem to meet the
   [shared writable mapping and POSIX filesystem requirements](../contracts/substrate.md).

## Verification entry point

`scripts/test-linux-x86-translation.sh` compiles three statically linked ARM64 checks,
runs each through the specified translator with a timeout and returns nonzero if
either fails. It needs `aarch64-linux-gnu-gcc` (or `AARCH64_CC`), an ARM64 cross-libc,
and a Linux user-mode translator executable.

```sh
sh scripts/test-linux-x86-translation.sh /path/to/qemu-aarch64
```

| Test file | Contract | Passing result |
| --- | --- | --- |
| `tests/host/linux_x86/translated_darwin_trap_test.c` | `svc` inside the guest address range enters the ARM64 `SIGSYS` handler, and Linux syscalls outside it pass through | The initial thread, a new thread and a forked child each receive one signal with matching PC/x16/x8, return 42 to guest code and successfully call Linux `getpid` |
| `tests/host/linux_x86/translated_shared_clone_test.c` | Parent reads the result of a private-file-table child that shares its address space | Child exits successfully and parent sees value 42 |
| `tests/host/linux_x86/translated_private_files_test.c` | A thread with `unshare(CLONE_FILES)` has independent Linux descriptors and independent translator descriptor metadata | Replacing the worker's descriptor with an eventfd leaves the parent's one-byte ordinary-file read successful |

The Linux kernel does not provide Darwin semantics. The planned dependency order is
`launcher → translator → ARM64 ikernel → Darwin dispatcher`, with
`fwprep → prepared root` as a separate input to the launcher.

On Ubuntu 24.04 WSL 2, stock QEMU 8.2 rejects the in-range syscall dispatch request
and the clone call. The clone test succeeds when built for and run directly on the
x86_64 WSL kernel. The native control for the Darwin trap test can be built and
run on ARM64 Linux with the test executable's `--native` option.

The [QEMU v10.2.0 patch](../../tools/linux_x86/patches/qemu-10.2-inclusive-syscall-dispatch.patch)
adds inclusive syscall dispatch to its existing user-mode dispatcher. Apply it
together with [qemu-10.2-process-vm-rw.patch](../../tools/linux_x86/patches/qemu-10.2-process-vm-rw.patch)
(`TARGET_NR_process_vm_readv`/`writev`, required by `ikernel`'s `memobj::make_entry`
safe guest reads and cross-task `mach_vm_read`) and
[qemu-10.2-dcz-64.patch](../../tools/linux_x86/patches/qemu-10.2-dcz-64.patch)
(sets user-mode `-cpu max` `DC ZVA` blocksize to 64 bytes instead of 512 bytes so
Apple `arm64e` `dyld`/`libsystem_platform` `bzero` never overruns adjacent stack
slots) from the root of a separate QEMU v10.2.0 checkout, then configure and build
the `aarch64-linux-user` target with `--disable-plugins` (QEMU 10.2.0's TCG plugin
bookkeeping asserts in `plugins/core.c:292` when a forked guest child spawns a new
pthread such as `ikernel`'s reaper thread) and run it with `-cpu max,pauth=off`
(matching `fwprep install -nopauth`, since QEMU linux-user does not implement
`PR_PAC_SET_ENABLED_KEYS`, while keeping SME `tpidr2_el0` intact for glibc
`pthread_exit` unwinding). On Ubuntu 24.04 WSL 2, the patched build passes the syscall
test for all three execution contexts. It still rejects the shared clone call
with `EINVAL`. That failure blocks the existing exec validation path used by
`posix_spawn` and `execve`.

After dcz-64, apply
[qemu-10.2-cacheline-64.patch](../../tools/linux_x86/patches/qemu-10.2-cacheline-64.patch).
The Linux runner's user-mode max CPU must expose 64-byte I/D lines as well as
64-byte DC ZVA blocks: ikernel's commpage already advertises Cache64. A 32-byte
emulated instruction line leaves stale translated code when firmware maintenance
steps by 64 bytes. `translated_jit_cacheline_test.c` checks shared-file and
mremap RW/RX aliases with both fixed-64 and runtime-stride maintenance. See the
[WebKit investigation](webkit-jit-cacheline.md) for live acceptance scope.
[Linux syscall user dispatch contract](https://www.kernel.org/doc/html/latest/admin-guide/syscall-user-dispatch.html)

An ARM64 Linux build of `ikernel` launched through the patched translator with
`--syscall-user-dispatch` logs that dispatch is enabled. With an empty test root,
startup reaches the loader and stops at the missing dyld shared-cache directory.
This verifies activation of the runtime option before a firmware-backed boot.

## Exec validation investigation: raw contracts remain unsupported

The initial investigation kept `kernel/proc.cpp` unchanged. The native/Android validation
operation remains correct; raw translated clone and unshare routes cannot satisfy its contract.
The explicit service implementation below now provides a separately tested alternative.
The script runs every check even after an earlier failure and exits nonzero for the
known substrate failures. Its `shared-clone --sigchld` invocation is a second control
of the shared-clone contract, not a workaround.

### Root cause and affected behavior

QEMU v10.2.0's `linux-user/syscall.c::do_fork` first removes `CLONE_VM | CLONE_VFORK`
when `CLONE_VFORK` is requested. It then rejects fork-like requests whose exit signal
is not `SIGCHLD`. The current helper requests no exit signal, which explains the
immediate `EINVAL`. Adding `SIGCHLD` only removes that first rejection: QEMU creates
a copy-on-write child and the parent's stack request still contains zero rather than
the child's result. Both `posix_spawn` and `execve` call this validator; zero must not
be mistaken for successful validation. Waiting for a successful child exit alone does
not transmit the guest errno.

A plain fork with a pipe or shared result mapping also needs a safe child execution
path. `validate_exec_image_impl` allocates `std::vector`/`std::string` objects and calls
the path resolver. Resolution can try the process-local open mutex and emit path logs.
Forking a multithreaded kernel can leave copied allocator or application lock state
owned by absent threads. `fork_guest` has extensive lock, VM-sharing and subsystem
hooks and changes guest-related state; using it as a helper is not an established
side-effect-free replacement. No child-side allocator/lock safety claim was verified.

Changing the exit signal also crosses the existing reaper boundary. The native helper
waits on its exact host PID with `__WCLONE`, without a host `SIGCHLD`. With `SIGCHLD`,
the host handler can enqueue a guest signal even for a helper absent from the guest
process table. `poll_children` and guest wait paths generally consume tracked exact
PIDs; the `P_ALL` optimization uses `WNOWAIT` rather than indiscriminately reaping.
The subreaper additionally tracks adopted helpers, and reparenting can change a
clone child's exit signal. A replacement needs explicit ownership through creator
exit and adoption, not only a successful `waitpid` during the happy path.

### Rejected private-thread alternative

A temporary pthread followed by `unshare(CLONE_FILES)` would preserve live locks and
allocator state, isolate file closes and avoid helper children. The Linux operation
works on WSL 2. However, QEMU's `linux-user/fd-trans.h` stores descriptor translators
in one process-global `target_fd_trans` array. `openat` and `close` unregister entries
by descriptor number; eventfd creation registers by number. Independent Linux tables
can therefore overwrite each other's translator metadata.

The new deterministic test creates an ordinary memfd in the parent. A worker unshares
its table, closes its inherited descriptor, opens an eventfd at the same index and
waits at barriers. The parent reads one byte from its own ordinary file while the
worker's eventfd remains open. Native Linux returns one byte. Patched ARM64 QEMU returns
`EINVAL`: its eventfd converter rejects a one-byte read on the parent's unrelated
file. Barriers fix the ordering, so this is not a probabilistic stress failure.
Ordinary validator opens/closes can likewise erase metadata for descriptors created
concurrently in the caller. Restricting the worker to ordinary files does not isolate
QEMU's descriptor bookkeeping.

### Verified results on Ubuntu 24.04 WSL 2

| Check | Native x86_64 control | Patched ARM64 QEMU |
| --- | --- | --- |
| Original shared-clone request | PASS, result 42 | FAIL, `EINVAL` |
| Shared-clone request with `SIGCHLD` | PASS, result 42 | FAIL, child exits but parent result remains 0 |
| Private-thread file-table metadata | PASS, one-byte read returns 1 | FAIL, unshare succeeds but parent read returns -1 / errno 22 |
| Darwin trap, initial/new/forked contexts | ARM64-only probe | PASS in all three contexts |

Both C probes compile with `-Wall -Wextra -Werror`; native controls use `gcc`, translated
probes use static `aarch64-linux-gnu-gcc`. The translation script deliberately remains
RED. Existing platform CTest checks pass 14/14; existing Linux x86 Python checks pass
13/13. `cmake --build build/linux-arm64 -j 4` succeeds with no rebuild needed, and
the translation shell script passes `sh -n`. The CodingPlan audit reports no errors
but scans zero files for these `.c` inputs, so it provides no C source coverage.

The empty-root ARM64 kernel smoke test still logs syscall user dispatch activation
and then aborts with exit 134 at the missing dyld shared-cache directory. This is a
firmware-input boundary, not a verified `launchd` boot or proof of later bootstrap
compatibility. Its log is kept separately at
`build/host-kernel-tools/ikernel-validation-stage-smoke-verified.log`.

### Alternatives assessed

1. **Translator file-table isolation.** Model fd-translation metadata per Linux file
   table, sharing it for ordinary pthreads and copying it on `unshare(CLONE_FILES)`.
   Cover descriptor creation, close/close_range, duplication, fork and thread exit;
   preserve synchronization and object lifetime. Then re-run the private-files test
   and prove the validator preserves stdin, POSIX record locks, exact Darwin errno,
   descriptor exhaustion behavior and thread-local cwd. No child/reaper state would
   be created by this design, but worker cancellation and process exit still need
   explicit ownership. The validator's runtime selection must be explicit; leave
   native/Android clone behavior intact.
2. **Pre-thread validation service (selected and implemented below).** Create an isolated helper before the kernel
   starts additional threads and use a framed request/result channel. Keep guest
   path resolution, cwd, sandbox policy, shebang interpretation and fallback choices
   in ikernel. The helper performs only resolved host-path file I/O with its own
   descriptors and returns bounded header/stat data and host errno for parent-side
   Darwin translation. Do not replace the full validator with an unchecked host
   executable-path test. Define request serialization, EINTR/partial I/O handling,
   service death and invalid replies as failure rather than validation success.
   Startup/exec/fork inheritance and reconnection must ensure one request cannot read
   another process's reply. Closing the last connection must stop the helper; creator
   death, orphan adoption and reaping must never leak a guest `SIGCHLD` or consume a
   guest child. Because a helper retains a long-lived descriptor snapshot, credential
   and filesystem-context changes also require an explicit equivalent permission
   check. This is a larger lifecycle/protocol change, not a safe local fork fallback.

Translator file-table isolation remains unimplemented. A firmware-backed bootstrap, guest ABI regression
suite, IPC/startup verification and hardware rendering remain unverified. No firmware
was fetched, and no firmware protection, key or cryptographic code was changed.

## Explicit translated exec-validation service

`--syscall-user-dispatch --exec-validation-helper /absolute/native/exec-validation-helper`
selects the service. Omitting the helper preserves the existing native clone path,
including on Android. The helper option without syscall user dispatch is rejected.
The separately executed binary must target the actual Linux host: x86_64 for this
WSL 2 setup. It can be built from a separate native CMake configuration; the target
is excluded from default builds:

```sh
cmake -S . -B build/native-exec-validation
cmake --build build/native-exec-validation --target exec-validation-helper
/path/to/patched/qemu-aarch64 ./build/linux-arm64/ikernel \
  --syscall-user-dispatch \
  --exec-validation-helper "$PWD/build/native-exec-validation/exec-validation-helper" \
  --root /path/to/prepared/root --scratch /path/to/scratch /sbin/launchd
```

This does not supply firmware or establish a supported boot. The default CMake
configuration's ARM64-specific source flags do not affect the isolated native helper
target. `scripts/test-exec-validation-service.sh /path/to/patched/qemu-aarch64`
builds native/ARM64 firmware-free fixtures and runs the positive service checks.
The older `test-linux-x86-translation.sh` retains raw substrate diagnostics and
deliberately returns nonzero for clone and private-table failures.

### Implementation boundaries

| File | Responsibility |
| --- | --- |
| `kernel/exec_validation_protocol.h` | Versioned fixed-width request/reply records; two SCM_RIGHTS descriptors per request |
| `kernel/exec_validation_service.{h,cpp}` | Pre-thread service launch, bounded readiness, caller-side file identity/permissions and independent request channels |
| `tools/exec_validation_server.cpp` | Isolated descriptor-only fstat/open/pread service executable |
| `kernel/proc.cpp` | Existing guest path, shebang/interpreter/fallback policy and Darwin errno mapping; chooses service only when explicitly started |
| `kernel/main.cpp`, `kernel/fileport.cpp`, `kernel/bsd.cpp` | Explicit selection and early startup; private descriptor lifetime and guest descriptor protection |

The dependency is `proc validator -> service client -> fixed local protocol -> native
descriptor-I/O server`. The server never receives or resolves a guest pathname.
The caller resolves the path under its guest root and cwd, retains the existing
pathname `X_OK` check, opens an `O_PATH` identity, then checks real-credential `X_OK`
and effective-credential `R_OK` on that pinned inode using `faccessat2` with
`AT_EMPTY_PATH`. The server receives the pin and a dedicated reply socket, rejects
non-regular inodes before opening them, then reopens its own received pin under
`/proc/self/fd/` and reads at most 512 bytes. The caller interprets shebangs, limits
them to one layer and retains the Sileo interpreter fallbacks. Host credentials
are inherited unchanged by the server; iDroid's guest uid/gid changes are virtual
and do not call host setuid/setgid.

Service transport/pinning/permission errors are returned separately from the
server's descriptor-I/O errno, then mapped to Darwin errno in `proc.cpp`.
`EMFILE`/`ENFILE` from the server retain the existing validator's early success
behavior. A caller unable to allocate the pin or reply sockets instead receives
mapped `EMFILE`/`ENFILE`; it never treats IPC failure as validation success. This
explicit translated-mode resource limit differs from the native helper, which
can close its private stdin to free a slot. Missing `faccessat2`/`AT_EMPTY_PATH`
support likewise fails closed rather than skipping caller-context checks.

### Ownership and synchronization

The service starts before any host threads and before `proc::init_first` enables
subreaping. Startup refuses an already active child-subreaper state. A double fork
and exec launch it in a new session; the intermediate child is exactly reaped
before guest signal handlers exist. The long-lived process is adopted outside
the guest process tree. Its death produces no guest-parent `SIGCHLD`, needs no
guest PID slot and is never consumed by guest wait/reaper paths.

One inherited seqpacket control endpoint accepts atomic requests across guest
forks. Each request attaches its own reply socket, so another thread/process
cannot consume the reply; no shared response lock or post-fork allocator state
is needed. A client that exits loses only its own reply endpoint. The server
uses nonblocking, `MSG_NOSIGNAL` replies, so abandoned endpoints cannot stall or
terminate it. It exits when all inherited control endpoints close. External init
reaps the orphan service; tests require its `/proc` entry to disappear after the
last client exits. It remains available when the creator exits while a forked
client retains its endpoint.

The control endpoint is immutable after successful startup, above
`fileport::kPrivate` and CLOEXEC. Fileport endpoint checks preserve it across
virtual exec/spawn cleanup and reject guest close/dup replacements; the BSD
descriptor-entry guard also hides it from guest reads/writes/fcntl operations.
Request pins and reply sockets move to the private range. The existing
`g_open_lock` guards their creation through reply receipt and cleanup, serializing
descriptor replacement and guest fork. Both validator call sites run before
their later exec/fork guards. This guard can be held for up to the five-second
reply deadline; no helper operation takes a kernel lock or calls back into
ikernel. Readiness also has a five-second deadline. Overlong/malformed/short or
closed replies fail closed; unexpected service death never falls back to the
unsupported clone path.

### Service test matrix

The dedicated script compiles new client/server fixtures with
`-Wall -Wextra -Werror`. A second ARM64 fixture links the actual `proc.cpp`
validation entry point, real `path.cpp` resolver and Darwin errno mapper using
function-section garbage collection; its test host supplies only logging and
native TID-cache bookkeeping. It does not substitute a test validator.

| Check | Result on native x86_64 and patched-QEMU ARM64 |
| --- | --- |
| Real descriptor-only service, separately executed native x86_64 binary | PASS |
| Distinct replies interleaved across four threads and four forked clients | PASS |
| O_PATH pin close preserves caller POSIX record locks and stdin | PASS |
| Caller-relative `/proc/self/fd/N`, caller execute permission, FIFO/directory rejection | PASS |
| Bad readiness, startup timeout, short/malformed/closed replies, malformed and abandoned requests | PASS, failures rejected |
| Private CLOEXEC endpoint, existing-subreaper refusal, immutable selection | PASS |
| Creator exit with surviving fork client; last client exit/reaping | PASS |
| Helper session isolation, unexpected helper death and no helper SIGCHLD | PASS |
| Caller descriptor exhaustion and subsequent recovery | PASS, explicit fail-closed `EMFILE` |
| Actual proc policy with unchanged native clone route under QEMU | Expected RED, Darwin errno 22 |
| Actual proc policy with explicit service | GREEN, paths/cwd, executable/script, nested/missing interpreter, permission/FIFO, fallback and Darwin errno |

The prior raw contract failures remain diagnostic evidence, not a failure of
the positive service suite. Full firmware bootstrap and guest ABI/rendering
validation remain pending firmware inputs and later substrate conformance.

Final verification also passes the ARM64 Linux kernel build, the native helper's
explicit CMake target and the default Android NDK30 kernel build. The Linux build
and policy fixture still report existing format-truncation/restrict warnings in
unrelated code. CodingPlan audits scan all new C++/header/Python sources and report
zero errors; the existing large main/fileport/bsd/proc files retain cohesion-budget
warnings. Existing platform CTest checks pass 14/14 and Python checks pass 13/13.

Both real ikernel empty-root startup modes were checked: dispatch alone and
dispatch plus the native service. The latter logs both service and dispatch
activation. Both then exit 134 at the absent dyld shared-cache directory; no
`launchd` execution or firmware-backed boot has been demonstrated. Separate logs
are `build/host-kernel-tools/ikernel-validation-stage-smoke-verified.log` and
`build/host-kernel-tools/ikernel-validation-service-smoke.log`.

### Available iPad input

A read-only check of only `Restore.plist` and `BuildManifest.plist` in the supplied
`iPad_Fall_2021_27.2.1_24B156_Restore.ipsw` identifies version 27.2.1, build 24B156,
and supported products iPad14,1/iPad14,2. The archive's 11,076,975,641-byte size and
J310 Wi-Fi device match `tools/fwprep/install.go`'s existing iPad14,1 profile;
the manifest also includes the J311 cellular board, for which that install profile
is not present. This identifies a suitable input for the existing iPad14,1 profile,
not a prepared root and not permission to substitute the default iPhone profile.
No firmware image was extracted, fetched or modified by this metadata check.
The next firmware-backed run requires an actual prepared iPad14,1 root with matching
identity, cache, registry and Data volume on the WSL Linux filesystem, as well as
the translated-runtime service and other substrate requirements above.
