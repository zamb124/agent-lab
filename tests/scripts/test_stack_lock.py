"""Контроллер pytest удерживает общий стенд до освобождения всех xdist-воркеров."""

import subprocess
import sys


def test_second_process_cannot_take_the_stack_during_pytest() -> None:
    contender = subprocess.run(
        [sys.executable, "-m", "scripts.testing.stack", "preflight"],
        text=True, capture_output=True, timeout=30,
    )
    assert contender.returncode != 0
    assert "Тестовый стек занят" in contender.stderr
