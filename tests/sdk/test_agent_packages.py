"""Install the exact artifacts users receive into clean Python and Node environments."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

from deploy.scripts.agent_stores import ROOT


def test_client_release(tmp_path: Path) -> None:
    output = tmp_path / "release"
    tools = tmp_path / "tools"
    bin_dir = tmp_path / "bin"
    env = dict(os.environ, UV_TOOL_DIR=str(tools), UV_TOOL_BIN_DIR=str(bin_dir))
    _ = env.pop("PYTHONPATH", None)
    _ = env.pop("NODE_PATH", None)

    def run(*args: str, cwd: Path = tmp_path) -> str:
        return subprocess.check_output(args, cwd=cwd, env=env, timeout=120, text=True)

    _ = run(
        sys.executable, "-m", "deploy.scripts.agent_packages", "--output", str(output), cwd=ROOT
    )
    (wheel,) = output.glob("*.whl")
    (tarball,) = output.glob("*.tgz")
    manifest = output / "SHA256SUMS"
    assert set(output.iterdir()) == {wheel, tarball, manifest}
    assert manifest.read_text() == "".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
        for p in sorted((wheel, tarball))
    )

    _ = run("uv", "tool", "install", "--python", sys.executable, str(wheel))
    assert "wiki.get_markdown" in run(str(bin_dir / "platform"), "guide")
    _ = run(
        str(tools / "linnex-platform-sdk/bin/python"),
        "-I",
        "-c",
        "from platform_sdk.mcp import AgentSession",
    )
    _ = run("npm", "install", "--ignore-scripts", "--no-audit", "--no-fund", str(tarball))
    _ = run(
        "node",
        "--input-type=module",
        "-e",
        """
        import { AgentSession, actions } from '@linnex/platform-sdk';
        import assert from 'node:assert/strict';
        for (const api of [AgentSession, actions]) assert.equal(typeof api, 'function');
        """,
    )
