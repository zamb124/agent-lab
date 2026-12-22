"""Build the TypeScript SDK once for the coordinator and its Python consumers."""

import asyncio
import os
from pathlib import Path

from scripts.testing.resources import RESOURCE_DIR
from tests.fixtures.shared_setup import SharedSetup

SDK = Path(__file__).resolve().parents[2] / "sdk/typescript"


async def build_sdk(setup: SharedSetup) -> None:
    async def build() -> None:
        process = await asyncio.create_subprocess_exec("npm", "run", "build", cwd=SDK)
        if await process.wait():
            raise RuntimeError("TypeScript SDK build failed")
        if not (SDK / "dist/index.js").is_file():
            raise FileNotFoundError(SDK / "dist/index.js")

    await setup.once("sdk-build", build)


if __name__ == "__main__":
    asyncio.run(build_sdk(SharedSetup(Path(os.environ[RESOURCE_DIR]))))
