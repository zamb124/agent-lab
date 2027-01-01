"""Run ffmpeg and ffprobe from multithreaded audio workers."""

import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from typing import Literal


class MediaToolUnavailable(FileNotFoundError):
    """The host lacks a required media tool."""


def run_media_tool(
    tool: Literal["ffmpeg", "ffprobe"],
    args: Sequence[str],
    *,
    input_bytes: bytes | None = None,
    timeout: float | None = None,
    check: bool = False,
) -> subprocess.CompletedProcess[bytes]:
    executable = shutil.which(tool)
    if executable is None:
        raise MediaToolUnavailable(f"{tool} was not found in PATH.")
    # On macOS, fork from a gRPC worker can deadlock before exec, outside
    # subprocess.run's timeout. An absolute path and close_fds=False select
    # posix_spawn. Python-created descriptors are non-inheritable by default.
    return subprocess.run(
        [os.path.abspath(executable), *args],
        close_fds=sys.platform != "darwin",
        stdin=subprocess.DEVNULL if input_bytes is None else None,
        input=input_bytes,
        capture_output=True,
        check=check,
        timeout=timeout,
    )
