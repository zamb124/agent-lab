"""OS-уровень изоляции дочерних процессов code-runner: RLIMIT, группы процессов и контроль RSS."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import os
import resource
import signal
import struct
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from core.imports import typed_view


class SandboxMemoryLimitExceededError(MemoryError):
    """Дочерний процесс песочницы превысил лимит оперативной памяти."""


class SandboxCpuLimitExceededError(TimeoutError):
    """Дочерний процесс песочницы превысил лимит процессорного времени."""


_DARWIN_PROC_PIDTASKINFO = 4
_DARWIN_TASKINFO_SIZE = 96


class _ProcPidinfoCallable(Protocol):
    def __call__(
        self,
        pid: int,
        flavor: int,
        arg: int,
        buffer_addr: int,
        buffersize: int,
    ) -> int: ...


def _load_darwin_proc_pidinfo() -> Callable[[int], int | None] | None:
    if sys.platform != "darwin":
        return None
    try:
        lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    except OSError:
        return None
    cfunc_type = ctypes.CFUNCTYPE(
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint64,
        ctypes.c_void_p,
        ctypes.c_int,
    )
    raw_fn = cfunc_type(("proc_pidinfo", lib))
    fn = typed_view(raw_fn, cfunc_type, _ProcPidinfoCallable)

    def _read_rss(pid: int) -> int | None:
        buf = ctypes.create_string_buffer(_DARWIN_TASKINFO_SIZE)
        ret = fn(
            pid,
            _DARWIN_PROC_PIDTASKINFO,
            0,
            ctypes.addressof(buf),
            _DARWIN_TASKINFO_SIZE,
        )
        if ret != _DARWIN_TASKINFO_SIZE:
            return None
        unpacked = struct.unpack_from("<QQ", buf.raw, 0)
        resident_bytes: int = unpacked[1]
        return resident_bytes

    return _read_rss


_DARWIN_READ_RSS = _load_darwin_proc_pidinfo()


def _linux_current_vmsize_bytes() -> int:
    status_path = Path("/proc/self/status")
    if not status_path.is_file():
        return 0
    with contextlib.suppress(OSError, ValueError):
        for line in status_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("VmSize:"):
                parts = line.split()
                if len(parts) >= 2:
                    return int(parts[1]) * 1024
    return 0


def _clamp_rlimit_pair(limit_kind: int, desired_soft: int, desired_hard: int) -> None:
    try:
        _current_soft, current_hard = resource.getrlimit(limit_kind)
    except (OSError, ValueError):
        return
    if current_hard != resource.RLIM_INFINITY:
        effective_hard = min(desired_hard, current_hard)
        effective_soft = min(desired_soft, effective_hard)
    else:
        effective_hard = desired_hard
        effective_soft = desired_soft
    with contextlib.suppress(OSError, ValueError):
        resource.setrlimit(limit_kind, (effective_soft, effective_hard))


def apply_process_rlimits(
    *,
    cpu_time_limit_seconds: int,
    memory_limit_mb: int,
    filesystem_limit_mb: int,
    apply_address_space_limit: bool = True,
    max_open_files: int = 256,
) -> None:
    """Устанавливает ядерные лимиты ресурсов внутри дочернего процесса перед запуском кода."""
    cpu_soft = max(1, int(cpu_time_limit_seconds))
    _clamp_rlimit_pair(resource.RLIMIT_CPU, cpu_soft, cpu_soft + 1)

    if filesystem_limit_mb >= 0:
        fs_bytes = max(1024 * 1024, int(filesystem_limit_mb) * 1024 * 1024)
        _clamp_rlimit_pair(resource.RLIMIT_FSIZE, fs_bytes, fs_bytes)

    _clamp_rlimit_pair(resource.RLIMIT_CORE, 0, 0)
    _clamp_rlimit_pair(resource.RLIMIT_NOFILE, max_open_files, max_open_files)

    if sys.platform == "linux" and apply_address_space_limit and memory_limit_mb > 0:
        mem_bytes = int(memory_limit_mb) * 1024 * 1024
        base_vm = _linux_current_vmsize_bytes()
        as_headroom = max(mem_bytes, base_vm + mem_bytes)
        _clamp_rlimit_pair(resource.RLIMIT_DATA, mem_bytes, mem_bytes)
        _clamp_rlimit_pair(resource.RLIMIT_AS, as_headroom, as_headroom)


def build_rlimit_preexec(
    *,
    cpu_time_limit_seconds: int,
    memory_limit_mb: int,
    filesystem_limit_mb: int,
    apply_address_space_limit: bool = True,
    max_open_files: int = 256,
) -> Callable[[], None]:
    def _preexec() -> None:
        apply_process_rlimits(
            cpu_time_limit_seconds=cpu_time_limit_seconds,
            memory_limit_mb=memory_limit_mb,
            filesystem_limit_mb=filesystem_limit_mb,
            apply_address_space_limit=apply_address_space_limit,
            max_open_files=max_open_files,
        )

    return _preexec


def read_process_rss_bytes(pid: int) -> int | None:
    """Возвращает текущий RSS процесса в байтах без запуска внешних утилит."""
    if pid <= 0:
        return None
    if sys.platform == "linux":
        statm_path = Path(f"/proc/{pid}/statm")
        with contextlib.suppress(OSError, ValueError):
            fields = statm_path.read_text(encoding="ascii").split()
            if len(fields) >= 2:
                resident_pages = int(fields[1])
                page_size = os.sysconf("SC_PAGE_SIZE")
                return resident_pages * page_size
        return None
    if sys.platform == "darwin" and _DARWIN_READ_RSS is not None:
        return _DARWIN_READ_RSS(pid)
    return None


def kill_process_group(pid: int) -> None:
    """Гарантированно завершает группу процессов одноразового вызова."""
    if pid <= 0:
        return
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        os.killpg(pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        os.kill(pid, signal.SIGKILL)


def is_cpu_rlimit_exit_code(returncode: int | None) -> bool:
    if returncode is None:
        return False
    sigxcpu = int(signal.SIGXCPU)
    return returncode in (-sigxcpu, 128 + sigxcpu)


async def monitor_process_rss(
    pid: int,
    *,
    memory_limit_mb: int,
    baseline_rss_bytes: int = 0,
    poll_interval_seconds: float = 0.04,
) -> bool:
    """Следит за ростом RSS процесса; возвращает True и убивает группу при превышении лимита."""
    if memory_limit_mb <= 0 or pid <= 0:
        return False
    limit_bytes = baseline_rss_bytes + int(memory_limit_mb) * 1024 * 1024
    while True:
        rss = read_process_rss_bytes(pid)
        if rss is None:
            return False
        if rss > limit_bytes:
            kill_process_group(pid)
            return True
        await asyncio.sleep(poll_interval_seconds)


__all__ = [
    "SandboxCpuLimitExceededError",
    "SandboxMemoryLimitExceededError",
    "apply_process_rlimits",
    "build_rlimit_preexec",
    "is_cpu_rlimit_exit_code",
    "kill_process_group",
    "monitor_process_rss",
    "read_process_rss_bytes",
]
