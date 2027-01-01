# SPDX-License-Identifier: GPL-3.0-or-later
"""Owned Linux process lifecycle for the host-kernel CLI."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import sys
import time

from tools.linux_x86.composition.linux_x86_micro_vm_container import (
    LinuxX86MicroVmContainer,
)
from tools.linux_x86.domain.boot_cache_warmer import BootCacheWarmer
from tools.linux_x86.host_cpu_topology import (
    DEFAULT_CPUFREQ_ROOT,
    detect_host_p_core_cpus,
    format_cpu_list,
)
from tools.linux_x86.infrastructure.adapters.filesystem_vulkan_icd_manifest_catalog_adapter import (
    DEFAULT_VULKAN_ICD_SEARCH_DIRECTORIES,
)
from tools.linux_x86.infrastructure.adapters.posix_fadvise_page_cache_advisor import (
    PosixFadvisePageCacheAdvisor,
)
from tools.linux_x86.shared_tb.session_async import (
    cleanup_owned_runtime,
    create_runtime_directory,
    prepare_store_path,
    probe_qemu,
    require_pidfd_support,
    stop_writer,
    wait_for_writer_ready,
)


def default_translation_cache_mib() -> int:
    """Size the TCG cache to what the host and its cgroup can hold across guests."""
    limits = []
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                limits.append(int(line.split()[1]) * 1024)
                break
    except (OSError, ValueError, IndexError):
        pass
    try:
        value = (Path("/sys/fs/cgroup/memory.max").read_text()).strip()
        if value != "max":
            limits.append(int(value))
    except (OSError, ValueError):
        pass
    if not limits:
        return 16
    available = min(limits)
    if available >= 24 * 1024**3:
        return 64
    if available >= 12 * 1024**3:
        return 64
    return 16


class LinuxSession:
    """Serialize lifecycle changes and signal only identified session processes."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.record = directory / "session.json"

    @staticmethod
    def identity(process_identifier: int):
        try:
            fields = Path(f"/proc/{process_identifier}/stat").read_text().rsplit(")", 1)[1].split()
            if fields[0] in ("Z", "X"):
                return None
            return Path("/proc/sys/kernel/random/boot_id").read_text().strip() + ":" + fields[19]
        except (OSError, IndexError):
            return None

    def load(self):
        try:
            state = json.loads(self.record.read_text())
            return state if isinstance(state, dict) else {}
        except (OSError, ValueError):
            return {}

    def alive(self, process):
        return (isinstance(process, dict) and isinstance(process.get("pid"), int)
                and process["pid"] > 1 and process.get("start") is not None
                and self.identity(process["pid"]) == process["start"])

    def launch(self, command, name, environment=None):
        with (self.directory / f"{name}.log").open("w") as output:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output,
                                       stderr=subprocess.STDOUT, start_new_session=True,
                                       close_fds=True, env=environment)
        return process, {"pid": process.pid, "start": self.identity(process.pid)}

    def terminate(self, process):
        if not self.alive(process):
            return
        # Each child is a session leader; never signal an inherited process group.
        try:
            if os.getpgid(process["pid"]) != process["pid"]:
                return
            os.killpg(process["pid"], signal.SIGTERM)
            deadline = time.monotonic() + 2
            while self.alive(process) and time.monotonic() < deadline:
                time.sleep(0.05)
            if self.alive(process):
                os.killpg(process["pid"], signal.SIGKILL)
        except ProcessLookupError:
            return

    def _terminate_scratch_processes(self):
        scratch = self.directory / "scratch"
        targets = {str(scratch), str(scratch.resolve())}
        uid = os.getuid()
        self_pid = os.getpid()
        matched = {}
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid <= 1 or pid == self_pid:
                continue
            try:
                if entry.stat().st_uid != uid:
                    continue
                args = (entry / "cmdline").read_bytes().split(b"\x00")
            except OSError:
                continue
            decoded = [a.decode("utf-8", "replace") for a in args if a]
            is_session_scratch = any(
                decoded[i] == "--scratch" and i + 1 < len(decoded) and decoded[i + 1] in targets
                for i in range(len(decoded))
            )
            if not is_session_scratch:
                continue
            identity = self.identity(pid)
            if identity is not None:
                matched[pid] = identity
        if not matched:
            return True
        for pid in matched:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if not any(self.identity(pid) == ident for pid, ident in matched.items()):
                return True
            time.sleep(0.05)
        for pid, ident in matched.items():
            if self.identity(pid) == ident:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if not any(self.identity(pid) == ident for pid, ident in matched.items()):
                return True
            time.sleep(0.05)
        return not any(self.identity(pid) == ident for pid, ident in matched.items())

    def stop(self, state):
        for name in ("web-panel", "host-audio", "ikernel", "gpu-host", "host-network"):
            self.terminate(state.get(name))
            (self.directory / f"{name}.pid").unlink(missing_ok=True)
        producers_stopped = self._terminate_scratch_processes()
        if isinstance(state.get("shared_tb_async_writer"), dict):
            if not producers_stopped:
                raise RuntimeError("scratch guest producers remain alive; async TB writer and session metadata preserved")
            stop_writer(state["shared_tb_async_writer"], self.identity)
            (self.directory / "shared-tb-writer.pid").unlink(missing_ok=True)
        (self.directory / "gpu.sock").unlink(missing_ok=True)
        (self.directory / "audio.sock").unlink(missing_ok=True)
        shutil.rmtree(self.directory / "scratch" / ".ikernel-shm", ignore_errors=True)
        self.record.unlink(missing_ok=True)

    def status(self, state):
        if not self.alive(state.get("ikernel")):
            print("Session:        STOPPED")
            return
        print("Session:        RUNNING (process alive; guest readiness unverified)")
        print(f"ikernel PID:    {state['ikernel']['pid']}")
        if self.alive(state.get("gpu-host")):
            print(f"gpu-host PID:   {state['gpu-host']['pid']}")
            if state.get("gpu_icd"):
                driver_kind = state.get("gpu_driver_kind", "unknown")
                print(f"GPU Vulkan ICD: {state['gpu_icd']} ({driver_kind})")
            if state.get("gpu_host_p_cores"):
                print(f"GPU-host P-cores: {state['gpu_host_p_cores']}")
        print(f"Panel TCP:      127.0.0.1:{state.get('panel_port', 'unknown')}")
        if state.get("translation_cache_mib") is not None:
            print(f"Translation cache: {state['translation_cache_mib']} MiB per process")
        if state.get("shared_tb_async_requested"):
            print("Shared TB:      async requested (cache use unverified; misses stay private)")
            store_path = state.get("shared_tb_store")
            if store_path:
                print(f"Shared TB store: {store_path}")
                try:
                    print(f"Shared TB disk occupancy: {Path(store_path).stat().st_size} bytes")
                except OSError:
                    print("Shared TB disk occupancy: unavailable")
            else:
                print("Shared TB store: unavailable")
                print("Shared TB disk occupancy: unavailable")
        elif state.get("shared_tb"):
            print("Shared TB:      enabled")
            store_path = state.get("shared_tb_store")
            if store_path:
                print(f"Shared TB store: {store_path}")
                try:
                    disk_bytes = Path(store_path).stat().st_size
                    print(f"Shared TB disk occupancy: {disk_bytes} bytes")
                except OSError:
                    print("Shared TB disk occupancy: unavailable")
            else:
                print("Shared TB store: unavailable")
                print("Shared TB disk occupancy: unavailable")
        else:
            print("Shared TB:      disabled")
        if state.get("shared_tb_async_requested"):
            writer = state.get("shared_tb_async_writer", {})
            if self.alive(writer):
                print(f"Async TB writer: running (PID {writer['pid']})")
            else:
                reason = "writer exited" if writer.get("ready") else writer.get("reason", "not running")
                print(f"Async TB writer: unavailable ({reason})")
        if self.alive(state.get("web-panel")):
            print(f"Web UI:         http://127.0.0.1:{state.get('web_port', 'unknown')}")
        if self.alive(state.get("host-network")):
            print("Network:        inheriting Linux route/DNS (guest Internet readiness unverified)")
        if self.alive(state.get("host-audio")):
            print(f"Audio:          Linux host bridge (PID {state['host-audio']['pid']})")

    def run(self, arguments):
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / "session.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.load()
            legacy = self.directory / "ikernel.pid"
            legacy_alive = False
            if not self.alive(state.get("ikernel")) and legacy.exists():
                try:
                    legacy_identifier = int(legacy.read_text())
                    legacy_alive = legacy_identifier > 1 and self.identity(legacy_identifier) is not None
                except ValueError:
                    legacy_alive = False
            if legacy_alive:
                print("Session:        UNVERIFIED (live legacy PID; ownership unknown)")
                if arguments.action == "status":
                    return 0
                raise RuntimeError("live legacy PID exists; inspect it manually; metadata preserved")
            if arguments.action == "status":
                self.status(state)
                return 0
            if arguments.action == "stop":
                self.stop(state)
                print("Session:        STOPPED")
                return 0
            if self.alive(state.get("ikernel")):
                print("Session already running")
                self.status(state)
                return 0
            # Legacy PID files cannot prove ownership. Refuse to overwrite a live one.
            legacy = self.directory / "ikernel.pid"
            if legacy.exists():
                try:
                    legacy_identifier = int(legacy.read_text())
                except ValueError:
                    legacy_identifier = 0
                if legacy_identifier > 1 and self.identity(legacy_identifier):
                    raise RuntimeError("unverified legacy PID exists; inspect it before starting")
            if not arguments.root:
                raise RuntimeError("--root must be an existing directory")
            root = Path(arguments.root).resolve()
            if not root.is_dir():
                raise RuntimeError("--root must be an existing directory")
            self.stop(state)
            # Retain scratch root, but clear transient .ikernel-shm so launchd never sees stale ASL/arena state.
            scratch = self.directory / "scratch"
            shutil.rmtree(scratch / ".ikernel-shm", ignore_errors=True)
            scratch.mkdir(exist_ok=True)
            state = {"panel_port": arguments.panel_port, "web_port": arguments.web_port}
            command = ["sh", str(Path(os.environ["IDROID_SESSION_REPOSITORY"]) / "scripts/idroid-x86"),
                       "_session-run", str(root), str(scratch), str(arguments.panel_port),
                       arguments.program]
            environment = dict(os.environ)
            if getattr(arguments, "trace_timeline", False):
                environment["IDROID_SESSION_TRACE_TIMELINE"] = "1"
            else:
                environment.pop("IDROID_SESSION_TRACE_TIMELINE", None)
            if getattr(arguments, "host_location", False):
                environment["IDROID_SESSION_LOCATION_SOCKET"] = str(self.directory / "location.sock")
                state["host_location"] = True
            else:
                environment.pop("IDROID_SESSION_LOCATION_SOCKET", None)
            if arguments.translation_cache_mib is not None:
                environment["QEMU_TB_SIZE"] = str(arguments.translation_cache_mib)
            environment.setdefault("QEMU_TB_SIZE", str(default_translation_cache_mib()))
            state["translation_cache_mib"] = environment["QEMU_TB_SIZE"]
            async_requested = bool(getattr(arguments, "shared_tb_async", False))
            async_writer_child = None
            if async_requested:
                translator_value = environment.get("IDROID_QEMU_AARCH64")
                if not translator_value:
                    translator_value = str(
                        Path(os.environ["IDROID_SESSION_REPOSITORY"])
                        / "build/host-kernel-tools/qemu-shared-build/qemu-aarch64"
                    )
                selected_translator = Path(translator_value).resolve()
                probe_qemu(selected_translator)
                environment["IDROID_SESSION_TRANSLATOR"] = str(selected_translator)
                environment["IDROID_QEMU_ASYNC_DIR"] = ""
            else:
                for key in ("IDROID_QEMU_ASYNC_TB", "IDROID_QEMU_ASYNC_CORE_STORE",
                            "IDROID_QEMU_ASYNC_DIR"):
                    environment.pop(key, None)
            if not async_requested and (getattr(arguments, "shared_tb", False) or
                                        environment.get("IDROID_SESSION_SHARED_TB") == "1"):
                if "IDROID_QEMU_SHARED_TB_STORE" in environment:
                    shared_tb_store = Path(environment["IDROID_QEMU_SHARED_TB_STORE"]).resolve()
                else:
                    shared_tb_store = root.parent / "cache" / "shared_tb.pool"
                shared_tb_store.parent.mkdir(parents=True, exist_ok=True)
                shared_tb_store.touch(exist_ok=True)
                os.chmod(shared_tb_store, 0o700)
                environment["IDROID_QEMU_PORTABLE_TB"] = "1"
                environment["IDROID_QEMU_PRECACHE"] = "1"
                environment["IDROID_QEMU_SHARED_TB_STORE"] = str(shared_tb_store)
                shared_qemu = (
                    Path(os.environ["IDROID_SESSION_REPOSITORY"])
                    / "build/host-kernel-tools/qemu-shared-build/qemu-aarch64"
                )
                if shared_qemu.is_file() and "IDROID_QEMU_AARCH64" not in environment:
                    environment["IDROID_QEMU_AARCH64"] = str(shared_qemu)
                state["shared_tb"] = True
                state["shared_tb_store"] = str(shared_tb_store)
            custom_shared_tb_dir = getattr(arguments, "shared_tb_dir", None)
            if async_requested:
                async_tb_dir = (
                    Path(custom_shared_tb_dir).resolve()
                    if custom_shared_tb_dir
                    else root.parent / "cache" / "tb_multi" / "async-v1"
                )
                environment["IDROID_QEMU_ASYNC_TB"] = "1"
                environment["IDROID_QEMU_ASYNC_CORE_STORE"] = str(async_tb_dir / "shared_core.tb")
                environment["IDROID_QEMU_SHARED_TB_MULTI"] = "1"
                environment["IDROID_QEMU_PORTABLE_TB"] = "1"
                environment["IDROID_QEMU_PRECACHE"] = "1"
                environment["IDROID_QEMU_SHARED_TB_DIR"] = str(async_tb_dir)
                state["shared_tb_async_requested"] = True
                state["shared_tb_multi"] = True
                state["shared_tb_dir"] = environment["IDROID_QEMU_SHARED_TB_DIR"]
                state["shared_tb_store"] = environment["IDROID_QEMU_ASYNC_CORE_STORE"]
            elif getattr(arguments, "shared_tb_multi", False) or environment.get("IDROID_SESSION_SHARED_TB_MULTI") == "1":
                if custom_shared_tb_dir:
                    shared_tb_dir = Path(custom_shared_tb_dir).resolve()
                elif "IDROID_QEMU_SHARED_TB_DIR" in environment:
                    shared_tb_dir = Path(environment["IDROID_QEMU_SHARED_TB_DIR"]).resolve()
                else:
                    shared_tb_dir = (root.parent / "cache" / "tb_multi").resolve()
                shared_tb_dir.mkdir(parents=True, exist_ok=True)
                os.chmod(shared_tb_dir, 0o700)
                environment["IDROID_QEMU_PORTABLE_TB"] = "1"
                environment["IDROID_QEMU_PRECACHE"] = "1"
                environment["IDROID_QEMU_SHARED_TB_MULTI"] = "1"
                environment["IDROID_QEMU_SHARED_TB_DIR"] = str(shared_tb_dir)
                state["shared_tb_multi"] = True
                state["shared_tb_dir"] = str(shared_tb_dir)
            children = []
            optional_children = []
            # Run preflight validation before launching any guest or host-service children.
            if environment.get("IDROID_SKIP_RUNTIME_PREFLIGHT") != "1" and (root / "System/Library/Caches/idroid").is_dir():
                from tools.linux_x86.application.use_cases.validate_runtime_preflight_use_case import (
                    ValidateRuntimePreflightUseCase,
                )
                from tools.linux_x86.infrastructure.adapters.filesystem_runtime_adapter import (
                    FilesystemRuntimeAdapter,
                )
                adapter = FilesystemRuntimeAdapter()
                repo_root = Path(environment.get("IDROID_SESSION_REPOSITORY", str(Path(__file__).resolve().parents[2])))
                runtime_dir = Path(environment.get("IDROID_X86_RUNTIME_DIR", str(Path.home() / ".local/share/idroid-x86/runtime")))
                manifest = ValidateRuntimePreflightUseCase(adapter, adapter, adapter).build_manifest(
                    repo_root=repo_root,
                    runtime_dir=runtime_dir,
                    guest_root=root,
                    env=environment,
                    auto_refresh_registry=(
                        getattr(arguments, "refresh_registry", False)
                        or environment.get("IDROID_AUTO_REFRESH_REGISTRY") == "1"
                    ),
                )
                (self.directory / "runtime-manifest.json").write_text(
                    json.dumps(manifest.to_dict(), indent=2) + "\n", encoding="utf-8"
                )
                if not manifest.overall_valid:
                    raise RuntimeError("runtime preflight failed: " + "; ".join(manifest.failures))
            try:
                panel = Path(os.environ.get("IDROID_SESSION_PANEL", str(
                    Path(os.environ["IDROID_SESSION_REPOSITORY"]) / "docker/web-panel.py")))
                if not getattr(arguments, "no_host_network", False):
                    provider = Path(os.environ.get("IDROID_SESSION_NETWORK", str(panel.with_name("host-network.py"))))
                    if not provider.is_file():
                        raise RuntimeError(f"missing host network provider: {provider}")
                    network_command = [sys.executable, str(provider), "--network-home", str(root.parent)]
                    child, state["host-network"] = self.launch(network_command, "host-network")
                    children.append(child)
                    state["network_home"] = str(root.parent)
                if arguments.gpu:
                    gpu_host = Path(os.environ.get("IDROID_SESSION_GPU_HOST", ""))
                    if not gpu_host.is_file():
                        raise RuntimeError(f"missing gpu-host executable: {gpu_host}")
                    gpu_socket = self.directory / "gpu.sock"
                    gpu_socket.unlink(missing_ok=True)
                    gpu_env = dict(os.environ)
                    icd_dirs_override = gpu_env.get("IDROID_VULKAN_ICD_DIRS", "").strip()
                    search_directories = (
                        tuple(entry for entry in icd_dirs_override.split(":") if entry)
                        if icd_dirs_override
                        else DEFAULT_VULKAN_ICD_SEARCH_DIRECTORIES
                    )
                    icd_selection = LinuxX86MicroVmContainer().build_vulkan_icd_selection_use_case(
                        search_directories=search_directories
                    ).execute(explicit_vk_icd_filenames=gpu_env.get("VK_ICD_FILENAMES"))
                    if icd_selection.manifest_path is not None:
                        gpu_env["VK_ICD_FILENAMES"] = icd_selection.manifest_path
                        state["gpu_icd"] = icd_selection.manifest_path
                    state["gpu_driver_kind"] = icd_selection.driver_kind
                    gpu_cmd = [str(gpu_host), "--surface-ram", str(arguments.surface_ram), str(gpu_socket)]
                    gpu_child, state["gpu-host"] = self.launch(gpu_cmd, "gpu-host", gpu_env)
                    children.append(gpu_child)
                    if gpu_env.get("IDROID_GPU_HOST_P_CORES", "1") != "0":
                        cpufreq_override = gpu_env.get("IDROID_CPUFREQ_ROOT", "").strip()
                        cpufreq_root = Path(cpufreq_override) if cpufreq_override else DEFAULT_CPUFREQ_ROOT
                        p_cores = detect_host_p_core_cpus(cpufreq_root=cpufreq_root)
                        if p_cores is not None:
                            try:
                                os.sched_setaffinity(gpu_child.pid, p_cores)
                                state["gpu_host_p_cores"] = format_cpu_list(p_cores)
                            except (AttributeError, OSError):
                                pass
                    sock_deadline = time.monotonic() + 5.0
                    while time.monotonic() < sock_deadline:
                        if gpu_child.poll() is not None:
                            raise RuntimeError("gpu-host exited during startup; inspect gpu-host.log")
                        if gpu_socket.exists():
                            break
                        time.sleep(0.05)
                    if not gpu_socket.exists():
                        raise RuntimeError("timed out waiting for gpu-host socket")
                    environment["IDROID_GPU_SOCKET"] = str(gpu_socket)
                audio_bridge = Path(os.environ.get("IDROID_SESSION_AUDIO", str(
                    Path(__file__).with_name("host_audio.py"))))
                has_audio_player = bool(
                    environment.get("IDROID_AUDIO_PLAYER")
                    or shutil.which("pw-play")
                    or shutil.which("aplay")
                )
                if not getattr(arguments, "no_host_audio", False) and audio_bridge.is_file() and has_audio_player:
                    audio_socket = self.directory / "audio.sock"
                    audio_socket.unlink(missing_ok=True)
                    environment["IDROID_AUDIO_SOCKET"] = str(audio_socket)
                    audio_cmd = [sys.executable, str(audio_bridge), "--audio-socket", str(audio_socket)]
                    if environment.get("IDROID_AUDIO_PLAYER"):
                        audio_cmd += ["--player", environment["IDROID_AUDIO_PLAYER"]]
                    audio_child, state["host-audio"] = self.launch(audio_cmd, "host-audio", environment)
                    children.append(audio_child)
                if getattr(arguments, "root", None):
                    shared_tb_store_value = environment.get("QEMU_SHARED_TB_STORE")
                    multi_tb_stores: list[Path] = []
                    if environment.get("IDROID_QEMU_SHARED_TB_MULTI") == "1" and environment.get("IDROID_QEMU_SHARED_TB_DIR"):
                        tb_dir = Path(environment["IDROID_QEMU_SHARED_TB_DIR"])
                        if tb_dir.is_dir():
                            core_tb = tb_dir / "shared_core.tb"
                            if core_tb.is_file():
                                multi_tb_stores.append(core_tb)
                            multi_tb_stores.extend(sorted(tb_dir.glob("app_*.tb")))
                    BootCacheWarmer(PosixFadvisePageCacheAdvisor()).warm(
                        root=Path(arguments.root),
                        shared_tb_store=(
                            Path(shared_tb_store_value) if shared_tb_store_value else None
                        ),
                        shared_tb_stores=multi_tb_stores or None,
                    )
                if async_requested:
                    writer_record = {"reason": "writer unavailable"}
                    runtime = None
                    try:
                        require_pidfd_support()
                        store_path = prepare_store_path(root.parent, async_tb_dir)
                        runtime = create_runtime_directory(self.directory)
                        environment["IDROID_QEMU_ASYNC_CORE_STORE"] = str(store_path)
                        environment["IDROID_QEMU_ASYNC_DIR"] = runtime["directory"]
                        state["shared_tb_store"] = str(store_path)
                        writer_path = Path(environment.get(
                            "IDROID_SESSION_TB_WRITER",
                            str(Path(os.environ["IDROID_SESSION_REPOSITORY"]) /
                                "build/host-kernel-tools/shared-tb-writer"),
                        ))
                        if not writer_path.is_file() or not os.access(writer_path, os.X_OK):
                            writer_record = {**runtime, "reason": f"missing executable: {writer_path}"}
                        else:
                            async_writer_child, writer_record = self.launch(
                                [str(writer_path), runtime["directory"], str(store_path)],
                                "shared-tb-writer",
                            )
                            writer_record.update(runtime)
                            optional_children.append(async_writer_child)
                            ready, reason = wait_for_writer_ready(
                                async_writer_child, writer_record,
                                self.directory / "shared-tb-writer.log", self.identity,
                            )
                            if not ready:
                                writer_record["reason"] = reason
                                stop_writer(writer_record, self.identity)
                                async_writer_child.wait(timeout=2)
                                async_writer_child = None
                            else:
                                writer_record["ready"] = True
                    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                        writer_record = {**(runtime or {}), **writer_record, "reason": str(error)}
                        if async_writer_child is not None:
                            try:
                                stop_writer(writer_record, self.identity)
                            except RuntimeError as stop_error:
                                writer_record["reason"] += f"; stop failed: {stop_error}"
                            try:
                                async_writer_child.wait(timeout=2)
                            except subprocess.TimeoutExpired:
                                pass
                            async_writer_child = None
                        elif runtime is not None:
                            cleanup_owned_runtime(runtime)
                    state["shared_tb_async_writer"] = writer_record
                    if not writer_record.get("ready"):
                        print(f"Async TB writer unavailable: {writer_record.get('reason', 'not running')}")
                child, state["ikernel"] = self.launch(command, "ikernel", environment)
                children.append(child)
                panel = Path(os.environ.get("IDROID_SESSION_PANEL", str(
                    Path(os.environ["IDROID_SESSION_REPOSITORY"]) / "docker/web-panel.py")))
                if arguments.web_port and panel.is_file():
                    panel_command = [sys.executable, str(panel), "--panel-host", "127.0.0.1",
                                     "--panel-port", str(arguments.panel_port), "--listen-host", "127.0.0.1",
                                     "--listen-port", str(arguments.web_port)]
                    browser_observer = (
                        os.environ.get("IDROID_SESSION_BOOT60_OBSERVE_DIR"),
                        os.environ.get("IDROID_SESSION_BOOT60_REFERENCE_A"),
                        os.environ.get("IDROID_SESSION_BOOT60_REFERENCE_B"),
                        os.environ.get("IDROID_SESSION_BOOT60_RUN_ID"),
                        os.environ.get("IDROID_SESSION_BOOT60_PHASE"),
                    )
                    if any(browser_observer) and not all(browser_observer):
                        raise RuntimeError("incomplete boot60 browser observer environment")
                    if all(browser_observer):
                        panel_command += [
                            "--boot60-observe-dir", browser_observer[0],
                            "--boot60-reference-a", browser_observer[1],
                            "--boot60-reference-b", browser_observer[2],
                            "--boot60-run-id", browser_observer[3],
                            "--boot60-phase", browser_observer[4],
                        ]
                    if state.get("host_location"):
                        panel_command += ["--location-socket", environment["IDROID_SESSION_LOCATION_SOCKET"]]
                    if state.get("network_home"):
                        panel_command += ["--network-home", state["network_home"]]
                    if root is not None:
                        panel_command += ["--peripheral-home", str(root.parent)]
                    native = panel.parent / "libidroid-panel-encoder.so"
                    if native.is_file():
                        panel_command += ["--native-encoder", str(native)]
                    child, state["web-panel"] = self.launch(
                        panel_command, "web-panel")
                    children.append(child)
                deadline = time.monotonic() + 0.6
                while time.monotonic() < deadline:
                    if any(child.poll() is not None for child in children):
                        raise RuntimeError("session process exited during startup; inspect session logs")
                    time.sleep(0.05)
                self.record.write_text(json.dumps(state))
                for name in ("ikernel", "web-panel", "gpu-host", "host-network", "host-audio"):
                    if name in state:
                        (self.directory / f"{name}.pid").write_text(str(state[name]["pid"]))
                for name in ("panel", "web"):
                    (self.directory / f"{name}.port").write_text(str(state[f"{name}_port"]))
                if isinstance(state.get("shared_tb_async_writer"), dict):
                    writer_pid = state["shared_tb_async_writer"].get("pid")
                    if isinstance(writer_pid, int) and writer_pid > 1:
                        (self.directory / "shared-tb-writer.pid").write_text(str(writer_pid))
            except BaseException as startup_error:
                self._rollback_start(state, children + optional_children, startup_error)
                raise startup_error
            self.status(state)
            return 0

    def _rollback_start(self, state, children, startup_error):
        # Preserve verified ownership if teardown cannot prove all producers stopped.
        self.record.write_text(json.dumps(state))
        writer_record = state.get("shared_tb_async_writer")
        writer_pid = writer_record.get("pid") if isinstance(writer_record, dict) else None
        if isinstance(writer_pid, int) and writer_pid > 1:
            (self.directory / "shared-tb-writer.pid").write_text(str(writer_pid))
        try:
            self.stop(state)
        except BaseException as cleanup_error:
            raise RuntimeError(
                f"startup failed ({startup_error}); cleanup incomplete ({cleanup_error}); "
                "verified session metadata was preserved"
            ) from cleanup_error
        for child in children:
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("start", "stop", "status"))
    parser.add_argument("--root", default="")
    parser.add_argument("--panel-port", type=int, default=27042)
    parser.add_argument("--web-port", type=int, default=18080)
    parser.add_argument("--program", default="/sbin/launchd")
    parser.add_argument("--trace-timeline", action="store_true",
                        help="enable ikernel bounded touch and swap diagnostic logging")
    parser.add_argument("--host-location", action="store_true",
                        help="enable local viewer Linux/manual location controls; sharing starts off")
    parser.add_argument("--no-host-network", action="store_true",
                        help="disable Linux route/DNS publication for isolated debugging")
    parser.add_argument("--no-host-audio", action="store_true",
                        help="disable Linux PipeWire/ALSA speaker forwarding")
    parser.add_argument("--translation-cache-mib", type=int,
                        help="QEMU translation cache cap per process in MiB; smaller caches may retranslate more")
    parser.add_argument("--shared-tb", action="store_true",
                        help="enable experimental shared-TB QEMU binary and portable TB pool")
    parser.add_argument("--shared-tb-multi", action="store_true",
                        help="enable opt-in multi-file TB cache (shared_core.tb + app_<name>.tb)")
    parser.add_argument("--shared-tb-dir",
                        help="custom directory for multi-file or async shared-TB cache")
    parser.add_argument("--shared-tb-async", action="store_true",
                        help="enable experimental core-only asynchronous TB persistence (requires --shared-tb-multi)")
    parser.add_argument("--gpu", action="store_true",
                        help="start Linux gpu-host and pass --gpu SOCKET to ikernel")
    parser.add_argument("--surface-ram", type=int, default=256,
                        help="surface RAM size in MiB for gpu-host (default 256)")
    parser.add_argument("--refresh-registry", action="store_true",
                        help="refresh stale guest registry via fwprep before boot")
    arguments = parser.parse_args()
    if arguments.host_location and not arguments.web_port:
        parser.error("--host-location requires a nonzero --web-port")
    if arguments.translation_cache_mib is not None and not 1 <= arguments.translation_cache_mib <= 4294967295:
        parser.error("--translation-cache-mib must be between 1 and 4294967295")
    if arguments.shared_tb_async and not arguments.shared_tb_multi:
        parser.error("--shared-tb-async requires --shared-tb-multi")
    if not all(0 <= port <= 65535 for port in (arguments.panel_port, arguments.web_port)):
        parser.error("ports must be between 0 and 65535")
    try:
        return LinuxSession(Path(os.environ["IDROID_X86_STATE"])).run(arguments)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"idroid-x86: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
