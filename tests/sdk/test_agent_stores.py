"""Exercise the release CLI and a real, isolated bare Git marketplace."""

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import cast

import pytest

from deploy.scripts import agent_stores as stores


def test_store_release(tmp_path: Path) -> None:
    root = tmp_path / "source"
    for src in (
        stores.LOCK,
        Path(stores.__file__),
        stores.ROOT / "LICENSE",
        stores.ROOT / "desktop/src-tauri/icons/icon.png",
        stores.ROOT / "core/identity/mcp_clients.json",
        stores.ROOT / "deploy/helm/agent-lab/values-prod.yaml",
    ):
        dst = root / src.relative_to(stores.ROOT)
        dst.parent.mkdir(parents=True, exist_ok=True)
        _ = shutil.copyfile(src, dst)

    def run(*args: str, ok: bool = True) -> str:
        result = subprocess.run(
            args,
            cwd=root,
            env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)},
            text=True,
            capture_output=True,
            timeout=30,
        )
        assert (result.returncode == 0) is ok, result.stderr
        return result.stdout + result.stderr

    script = (sys.executable, "deploy/scripts/agent_stores.py")
    _ = run(*script, "check")
    initial = run(*script, "release")
    assert "MCP Registry disabled" in initial and "Git marketplace disabled" in initial
    (first,) = (root / ".cache/agent-stores").iterdir()
    assert run(*script, "release") == initial
    manifest = cast(dict[str, object], json.loads((first / "server.json").read_bytes()))
    assert manifest["remotes"] == [{"type": "streamable-http", "url": stores.RESOURCE}]
    gemini = cast(
        dict[str, object], json.loads((first / "marketplace/gemini-extension.json").read_bytes())
    )
    assert gemini["mcpServers"] == {"linnex": {"type": "http", "url": stores.RESOURCE}}
    for channel in ("codex", "claude", "cursor"):
        with zipfile.ZipFile(first / (channel + ".zip")) as archive:
            path = "mcp.json" if channel == "cursor" else ".mcp.json"
            config = cast(dict[str, dict[str, dict[str, object]]], json.loads(archive.read(path)))
            server = config["mcpServers"]["linnex"]
            assert server["url"] == stores.RESOURCE
            assert server.keys() <= {"type", "url", "extensions"}
            assert all(
                archive.read(f) == (first / "marketplace/plugins" / channel / f).read_bytes()
                for f in archive.namelist()
            )

    repo = tmp_path / "plugins.git"
    _ = run("git", "init", "--bare", "-b", "main", str(repo))
    stores.publish_marketplace(first / "marketplace", str(repo))
    stores.publish_marketplace(first / "marketplace", str(repo))
    history = ("git", "-C", str(repo), "rev-list", "--count", "main")
    assert run(*history).strip() == "1"
    # Packaging-only edit. It must never trigger a registry version bump.
    with (root / "LICENSE").open("a") as license_file:
        _ = license_file.write("\n")
    assert "agent-stores-update" in run(*script, "check", ok=False)
    _ = run(*script, "update")
    (second,) = set(first.parent.iterdir()) - {first}
    assert (second / "server.json").read_bytes() == (first / "server.json").read_bytes()
    stores.publish_marketplace(second / "marketplace", str(repo))
    assert run(*history).strip() == "2"
    with pytest.raises(SystemExit, match="stale release"):
        stores.publish_marketplace(first / "marketplace", str(repo))
    assert run(*history).strip() == "2"
    _ = (second / "marketplace/.env").write_text("unexpected")
    assert "Modified local" in run(*script, "release", ok=False)
    with pytest.raises(SystemExit, match="same versions"):
        stores.publish_marketplace(second / "marketplace", str(repo))
    assert run(*history).strip() == "2"
