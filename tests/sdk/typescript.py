"""Build the TypeScript SDK once for the coordinator and its Python consumers."""

import asyncio
import os
import sys
from pathlib import Path

from scripts.testing.resources import RESOURCE_DIR
from tests.fixtures.process import spawn_tool
from tests.fixtures.shared_setup import SharedSetup

SDK = Path(__file__).resolve().parents[2] / "sdk/typescript"


async def build_sdk(setup: SharedSetup) -> None:
    async def build() -> None:
        # tsc lives in the root node_modules, which UI setup can replace with npm ci.
        process = await spawn_tool(
            sys.executable, "-m", "scripts.dev.ui_dependencies", "npm", "--prefix", str(SDK), "run", "build",
        )
        try:
            if await process.wait():
                raise RuntimeError("TypeScript SDK build failed")
        finally:
            if process.returncode is None:
                process.kill()
                _ = await process.wait()
        if not (SDK / "dist/index.js").is_file():
            raise FileNotFoundError(SDK / "dist/index.js")

    await setup.once("sdk-build", build)


if __name__ == "__main__":
    asyncio.run(build_sdk(SharedSetup(Path(os.environ[RESOURCE_DIR]))))
