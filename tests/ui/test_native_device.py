"""A stalled device must release its lane and leave no device commands running."""

import os
import sys
from pathlib import Path

import pytest

from tests.ui.e2e.native_device import execute


async def test_device_timeout_reaps_unresponsive_child(tmp_path: Path) -> None:
    pid_file = tmp_path / "pid"
    command = """import os, pathlib, signal, sys
pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))
signal.pause()
"""
    with pytest.raises(TimeoutError, match="did not respond"):
        _ = await execute(sys.executable, "-S", "-c", command, str(pid_file), timeout=1)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)
    assert await execute(sys.executable, "-S", "-c", "print('ready')") == "ready"


async def test_device_command_from_path_does_not_fork_mac_worker(tmp_path: Path) -> None:
    # Audit in a disposable interpreter. Audit hooks cannot be removed from an xdist worker.
    tool = tmp_path / "device-cli"
    tool.symlink_to(sys.executable)
    command = """import asyncio, os, sys
from tests.ui.e2e.native_device import execute
os.environ["PATH"] = sys.argv[1]
spawns = []
sys.addaudithook(lambda event, args: spawns.append(args[0]) if event == "os.posix_spawn" else None)
print(asyncio.run(execute("device-cli", "-S", "-c", "print('ready')")))
if sys.platform == "darwin":
    assert spawns == [os.path.join(sys.argv[1], "device-cli")], spawns
"""
    assert await execute(sys.executable, "-S", "-c", command, str(tmp_path)) == "ready"
