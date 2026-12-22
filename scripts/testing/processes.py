"""Liveness of local test processes."""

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
