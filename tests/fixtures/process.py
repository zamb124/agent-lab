"""Launch test tools from multithreaded workers."""

import asyncio
import os
import shutil
import sys
from collections.abc import Mapping


async def spawn_tool(
    program: str,
    *args: str,
    env: Mapping[str, str] | None = None,
    stdin: int | None = None,
    stdout: int | None = None,
    stderr: int | None = None,
) -> asyncio.subprocess.Process:
    # On macOS a fork can hang inside gRPC before asyncio can enforce a timeout.
    # CPython uses posix_spawn with a path and close_fds=False. Preserve venv symlinks.
    if sys.platform == "darwin" and not os.path.dirname(program):
        executable = shutil.which(program, path=os.pathsep.join(os.get_exec_path(env)))
        if executable is None:
            raise FileNotFoundError(program)
        program = os.path.abspath(executable)
    return await asyncio.create_subprocess_exec(
        program, *args, env=env, stdin=stdin, stdout=stdout, stderr=stderr, close_fds=sys.platform != "darwin",
    )
