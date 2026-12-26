"""Liveness of local test processes."""

import ctypes
import os

import psutil


def is_live(process: psutil.Process | int) -> bool:
    """A zombie has no sockets and only its parent can reap it."""
    try:
        if isinstance(process, int):
            process = psutil.Process(process)
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        return True


# <sys/proc_info.h>. These filters run in the kernel without opening each
# process. In particular a foreign fork blocked before exec can hang getsid,
# KERN_PROC_ALL and even proc_pidpath for minutes on macOS.
PROC_PGRP_ONLY = 2
PROC_UID_ONLY = 4
PROC_PPID_ONLY = 6


def darwin_pids(kind: int, value: int) -> list[int]:
    libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    capacity = 128
    while True:
        buf = (ctypes.c_int * capacity)()
        _ = ctypes.set_errno(0)
        size = int(libproc.proc_listpids(kind, value, buf, ctypes.sizeof(buf)))
        if size < 0 or (not size and ctypes.get_errno()):
            raise OSError(ctypes.get_errno(), "proc_listpids failed")
        if size < ctypes.sizeof(buf):
            return buf[:size // ctypes.sizeof(ctypes.c_int)]
        capacity *= 2


def darwin_run_pids(stack_pids: tuple[int, ...] = ()) -> set[int]:
    # Stack services outlive their launcher and are reparented to launchd.
    pending = [os.getpid(), *(pid for pid in stack_pids if pid > 1)]
    seen = set(pending)
    while pending:
        for pid in darwin_pids(PROC_PPID_ONLY, pending.pop()):
            if pid > 1 and pid not in seen:
                pending.append(pid)
                seen.add(pid)
    return seen
