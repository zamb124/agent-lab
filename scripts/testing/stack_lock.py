"""Один владелец общих портов, баз и процессов тестового стенда на машине."""

from __future__ import annotations

import fcntl
import os
from typing import BinaryIO

STACK_LOCK_FD = "LINNEX_TEST_STACK_LOCK_FD"
_LOCK_PATH = "/tmp/linnex-test-stack.lock"


def acquire_stack(*, wait: bool = False) -> BinaryIO:
    # Путь вне масок очистки. Inode живёт между запусками, блокировка — до close или выхода процесса.
    inherited = os.environ.pop(STACK_LOCK_FD, None)
    if inherited is None:
        fd = os.open(_LOCK_PATH, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    else:
        # The supervisor retains the same open file description while pytest runs.
        # Validate the inode and take flock even on a passed descriptor.
        fd = int(inherited)
        if not os.path.samestat(os.fstat(fd), os.stat(_LOCK_PATH, follow_symlinks=False)):
            raise RuntimeError("Invalid inherited test stack lock")
        os.set_inheritable(fd, False)
    handle = os.fdopen(fd, "r+b")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise RuntimeError("Тестовый стек занят. Дождитесь завершения подготовки или pytest.") from exc
    return handle
