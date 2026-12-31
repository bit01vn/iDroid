<!-- SPDX-License-Identifier: GPL-3.0-or-later -->

# Linux x86_64 Syscall Dispatch & Mach IPC Profiling Plan (F02)

Status: Implemented (default-OFF `--syscall-profile` in `kernel/syscall_profile.h`; F02 live boot evidence recorded; P0/P1 async-signal-safety, `CLOCK_THREAD_CPUTIME_ID` + `CLOCK_MONOTONIC` split, MIG overflow, and fork-reset fixes applied).

## 1. End-to-End Guest `svc #0x80` Path on Linux x86_64

```text
guest svc #0x80 (pc in [vm::kGuestLo, vm::guest_hi()))
  -> QEMU v10.2.0 sys_dispatch() (qemu-10.2-inclusive-syscall-dispatch.patch)
  -> SIGSYS delivered to ikernel signal handler (kernel/signals.cpp:2315)
       call_enter(th, uc)
  -> trap::dispatch(uc) (kernel/trap.cpp:245)
       proc::stay_if_ending()
       call(uc) (kernel/trap.cpp:160-240)
         ├── x16 == 0x80000000: platform call (kernel/trap.cpp:160)
         ├── int64_t(x16) < 0:  Mach trap -> trap::mach(c, -x16, a)
         │                        └── M_mach_msg{,2,_overwrite}_trap (kernel/mach.cpp:288-314)
         │                              -> ipc::mach_msg(c, m) (kernel/ipc.cpp:4971)
         │                                   └── kobject MIG: serve_kobject_message(...) (kernel/ipc.cpp:5130)
         └── x16 >= 0 (0=ind.): BSD syscall -> trap::bsd(c, n, a) (kernel/bsd.cpp:3987)
       proc::stay_if_ending()
       apply_darwin_mask_to_sigset(...) (kernel/signals.cpp:2323)
  -> Linux rt_sigreturn -> QEMU resumes guest execution
```

### Configuration & Activation
- `scripts/idroid-x86:124-129` passes `--syscall-user-dispatch` to `ikernel` under `qemu-aarch64`.
- `kernel/main.cpp:135,146,457` parses `--syscall-user-dispatch` and calls `install_guest_syscall_dispatch(syscall_user_dispatch)`.
- `kernel/signals.cpp:2999-3007` calls `prctl(PR_SET_NO_NEW_PRIVS, 1, ...)` and `enable_guest_syscall_user_dispatch()`.
- `kernel/signals.cpp:75-83` calls `prctl(PR_SET_SYSCALL_USER_DISPATCH, kInclusiveDispatch=2, vm::kGuestLo, vm::guest_hi() - vm::kGuestLo, 0UL)` (also re-enabled on thread/fork paths at `kernel/signals.cpp:1479,2936`).
- `tools/linux_x86/patches/qemu-10.2-inclusive-syscall-dispatch.patch:1-67` adds `PR_SYS_DISPATCH_INCLUSIVE_ON` (`2`) to `linux-user/qemu.h` (`TaskState::sys_dispatch_inclusive`) and `linux-user/syscall.c` (`do_prctl_syscall_user_dispatch`, `sys_dispatch`). Any translated syscall with `pc` inside `[sys_dispatch, sys_dispatch + sys_dispatch_len)` (except `is_vdso_sigreturn(pc)`) takes the `SIGSYS` path.

### Difference vs. Android arm64 `seccomp`
- **Android arm64:** `kernel/signals.cpp:3009-3020` installs a BPF `SECCOMP_SET_MODE_FILTER` (`SECCOMP_FILTER_FLAG_TSYNC`) returning `SECCOMP_RET_TRAP` for `[kGuestLo, guest_hi())`. On top of that, `kernel/loader.cpp:974,1043` and `kernel/entry.S:5-7` rewrite >99% of `svc #0x80` sites in `libsystem_kernel` and `dyld` to jump straight to `idroid_fast_svc_entry` in userspace, avoiding the `seccomp`/`SIGSYS` round-trip.
- **Linux x86_64 SUD:** Uses `PR_SYS_DISPATCH_INCLUSIVE_ON` emulated by QEMU `sys_dispatch()` instead of host BPF `seccomp`. Every guest `svc #0x80` in the guest range crosses `QEMU -> SIGSYS -> ikernel -> rt_sigreturn -> QEMU`, making both per-trap dispatch overhead and high-frequency IPC/BSD calls directly visible in wall/CPU time.

## 2. F02 Profiler Design (Bounded, Default-OFF)

- **Gate:** Default OFF. Enabled only with `--syscall-profile` or `IDROID_IKERNEL_SYSCALL_PROFILE=1` (parsed once in `kernel/main.cpp` before entering the guest). Zero allocations or clock reads when disabled (single relaxed bool branch).
- **Scope:** Per-process fixed-size open-addressed / direct-indexed tables (no dynamic growth in hot path), capturing:
  - BSD syscall number (`n`) -> count, total wall ns (`CLOCK_MONOTONIC`), total thread CPU ns (`CLOCK_THREAD_CPUTIME_ID`), error count.
  - Mach trap number (`-x16`) -> count, total wall ns, total thread CPU ns.
  - `ipc::mach_msg` send/recv splits and MIG message ID (`a.id`) -> count, total wall ns, kobject kind (`mig::Kobj`).
- **Process targeting:** Always record `SpringBoard` (matched by `g_exe_path` basename) plus a bounded top-N table (e.g. 16 slots) for other active processes.
- **Existing name tables reused:** `bsd_name(n)` (`kernel/trap.cpp:89`), `mach_name(n)` (`kernel/trap.cpp:94`), `mig_names.inc` (`kernel/ipc.cpp:30`).
- **Overhead guard:** Sample `CLOCK_MONOTONIC` on every call only when `--syscall-profile` is active; make `CLOCK_THREAD_CPUTIME_ID` optional (or every Kth call / non-blocking subset) if vDSO overhead matters under QEMU.
- **Bounded dump:** Emit a compact summary line set on process exit (`proc::on_exit`) or on a periodic interval / signal (e.g. `SIGUSR2`) capped to top 20 BSD + top 20 Mach + top 20 MIG IDs. No continuous per-trap logging.

## 3. Exact Hook Points in `kernel/`

1. `kernel/main.cpp:135-150` — parse `--syscall-profile` / `IDROID_IKERNEL_SYSCALL_PROFILE=1`.
2. `kernel/trap.cpp:169-186` — wrap `mach(c, n, a)` with profiler begin/end.
3. `kernel/trap.cpp:218-235` — wrap `bsd(c, n, a)` (after `sigreturn` fast-path at line 205) with profiler begin/end.
4. `kernel/ipc.cpp:5129-5138` — wrap `serve_kobject_message(c, a, kind, kdata, kpid, buf)` (keyed by `a.id` and `kind`) and the `receive(...)` call at line 5136.
5. `kernel/signals.cpp:2315-2326` — optional outer `SIGSYS` handler bracket to measure `trap::dispatch` + `call_enter`/`call_leave` overhead vs. handler body.

## 4. Candidate Z4 Optimization Targets (Post-F02)

1. **High-frequency non-blocking BSD syscalls** (e.g. `gettimeofday`, `getpid`, `issetugid`, `csops`, `fcntl`, `ulock_wait` fast paths) paying full `SIGSYS` + `rt_sigreturn` cost under QEMU SUD.
2. **Mach/MIG hot paths in `ipc::mach_msg`** (`kernel/ipc.cpp:4971-5138`), especially repeated kobject MIG queries and `receive()` wake/wait churn in `SpringBoard`.
3. **Signal mask mirroring** (`apply_darwin_mask_to_sigset` at `kernel/signals.cpp:2323`) and `proc::stay_if_ending()` on every trap entry/exit (`kernel/trap.cpp:246,248`) if profiler shows significant time outside `bsd()`/`mach()`.
4. **SUD vs. userspace fast trampoline:** evaluating whether selective `svc #0x80` rewriting (analogous to Android's `idroid_fast_svc_entry` in `kernel/entry.S:5-7`) can safely avoid QEMU `SIGSYS` round-trips for leaf syscalls on x86_64.
