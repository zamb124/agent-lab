"""One private set of Desktop executables per test run, shared by Make, SDK and UI."""

import asyncio
import os
import shutil
import sys
from pathlib import Path
from typing import Literal

from scripts.build.desktop_sidecar import DESKTOP, prepare
from scripts.testing.resources import RESOURCE_DIR
from tests.fixtures.shared_setup import SharedSetup
from tests.ui.desktop.updater import build_test_bundle

type Binary = Literal["core_stdio", "linnex-agent", "linnex-agent-app"]
_DEBUG = DESKTOP / "target" / "debug"


async def desktop_binary(name: Binary, *, standalone: Path | None = None) -> Path:
    """Keep executables together. Tauri locates the IDE agent next to the running window."""
    folder = os.environ.get(RESOURCE_DIR)
    root = Path(folder) if folder is not None else standalone
    if root is None:
        raise RuntimeError("Desktop build needs a run directory")
    setup = SharedSetup(root)
    binaries = root / "desktop"
    suffix = ".exe" if os.name == "nt" else ""

    def tools() -> None:
        agent = prepare(None, "debug", driver=True)
        binaries.mkdir()
        _ = shutil.copy2(agent, binaries / f"linnex-agent{suffix}")
        _ = shutil.copy2(_DEBUG / "examples" / f"core_stdio{suffix}", binaries)

    async def window() -> None:
        process = await asyncio.create_subprocess_exec(
            "cargo", "build", "--locked", "-p", "linnex-agent-app", "--features", "e2e", cwd=DESKTOP
        )
        if await process.wait():
            raise RuntimeError("Could not build the Desktop WebDriver executable")
        _ = await asyncio.to_thread(shutil.copy2, _DEBUG / f"linnex-agent-app{suffix}", binaries)

    await setup.once("desktop-prepare", lambda: asyncio.to_thread(tools))
    if name == "linnex-agent-app":
        await setup.once("desktop-binary", window)
    executable = binaries / f"{name}{suffix}"
    if not executable.is_file():
        raise FileNotFoundError(executable)
    return executable


async def prepare_updater(shared_setup: SharedSetup) -> Path:
    """Build the signed test bundle once, before any scenario copies it."""
    key = shared_setup.directory / "test.key"

    async def prepare() -> None:
        # Tauri overwrites the debug target with an updater-specific configuration.
        # Snapshot the regular E2E application before producing the signed bundle.
        _ = await desktop_binary("linnex-agent-app")
        await asyncio.to_thread(build_test_bundle, key)

    await shared_setup.once("desktop-updater", prepare)
    return key


async def prebuild(step: str) -> None:
    if step == "desktop-updater":
        _ = await prepare_updater(SharedSetup(Path(os.environ[RESOURCE_DIR])))
        return
    targets: dict[str, Binary] = {
        "desktop-prepare": "core_stdio",
        "desktop-binary": "linnex-agent-app",
    }
    _ = await desktop_binary(targets[step])


if __name__ == "__main__":
    asyncio.run(prebuild(sys.argv[1]))
