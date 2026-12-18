"""Один владелец общих портов, баз и процессов тестового стенда на машине."""

from __future__ import annotations

import fcntl
import os
from typing import BinaryIO


def acquire_stack(*, wait: bool = False) -> BinaryIO:
    # Путь вне масок очистки. Inode живёт между запусками, блокировка — до close или выхода процесса.
    fd = os.open("/tmp/linnex-test-stack.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    handle = os.fdopen(fd, "r+b")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise RuntimeError("Тестовый стек занят. Дождитесь завершения подготовки или pytest.") from exc
    return handle
