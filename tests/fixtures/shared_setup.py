"""Coordinate persistent setup only. Clients and connection pools stay on their event loops."""

import os
import tempfile
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from enum import StrEnum, unique
from pathlib import Path
from typing import Literal

import pytest

from scripts.testing.resources import RESOURCE_DIR, startup, startup_status, wait_for_startup
from tests.timing.contention import actor, measure_wait, resource_lock


def exclusive_slot(
    name: Literal["telegram-poll", "livekit-egress", "desktop-e2e"],
) -> AbstractAsyncContextManager[None]:
    """One lease per single-consumer service, independent of the worker count."""
    directory = Path(tempfile.gettempdir())
    if name == "desktop-e2e":
        return resource_lock(directory / "linnex-desktop-e2e.lock", timeout=600)
    return resource_lock(directory / f"linnex-test-{name}.lock", timeout=30)


@unique
class SharedFixture(StrEnum):
    """Fixture name → receipt shared by pytest workers and the controller."""

    cross_language_tools = "cross-language-tools"
    editor_templates = "editor-templates"
    router_executable = "router-executable"
    sdk_documentation = "sdk-documentation"
    sdk_manifest = "sdk-manifest"
    tool_sources = "tool-sources"
    embed_stream = "embed-program"
    geo_directory_ready = "geo"
    networkle_companies_initialized = "networkle-companies"
    search_worker_prerequisites = "runet"
    storefront_loopback = "storefront-loopback"
    zoned_shop = "zoned-shop"

    def receipt(self, language: object = None) -> str:
        if self not in (self.editor_templates, self.sdk_documentation, self.tool_sources):
            return self.value
        from core.capabilities import CAPABILITY_LANGUAGES

        if not isinstance(language, str) or language not in CAPABILITY_LANGUAGES:
            raise ValueError(f"Missing or invalid language for {self.name}: {language!r}")
        return f"{language}/{self.value}"


type CatalogStep = Literal[
    SharedFixture.cross_language_tools,
    SharedFixture.editor_templates, SharedFixture.sdk_documentation, SharedFixture.tool_sources, SharedFixture.sdk_manifest,
]
type ProgramStep = Literal[SharedFixture.embed_stream, "sandbox-program"]
type SetupStep = SharedFixture | ProgramStep | Literal[
    "platform", "sdk-build", "desktop-prepare", "desktop-binary", "desktop-updater",
]


@dataclass(frozen=True, slots=True)
class SharedSetup:
    directory: Path

    async def once(self, step: SetupStep, prepare: Callable[[], Awaitable[None]]) -> None:
        # The atomic receipt elects a single producer. Readers never queue for a write lock.
        current = startup_status(self.directory, step)
        if current is None:
            with startup(self.directory, step, join=True, owner=actor()) as elected:
                if elected:
                    await prepare()
                    return
            current = startup_status(self.directory, step)
        if current is None:
            raise RuntimeError(f"Missing startup receipt for {step}")
        if current.status == "ready":
            return
        holder = current.owner or f"pid={current.pid} {step}"
        with measure_wait(step, lambda: holder):
            # A cold Sandbox validation can take 260s.
            timeout = 300 if step == "sandbox-program" else 180
            await wait_for_startup(self.directory, step, current, timeout=timeout)

    async def catalog(
        self, step: CatalogStep, fetch: Callable[[], Awaitable[str]], *, language: str | None = None,
    ) -> str:
        directory = (self.directory / step.receipt(language)).parent
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        return await SharedSetup(directory)._artifact(step, "json", fetch)

    async def program_id(self, step: ProgramStep, publish: Callable[[], Awaitable[str]]) -> str:
        return await self._artifact(step, "id", publish)

    async def _artifact(
        self, step: ProgramStep | CatalogStep, extension: str, publish: Callable[[], Awaitable[str]],
    ) -> str:
        """Read only after the owner has closed the file and published a ready receipt."""
        path = self.directory / f"{step}.{extension}"

        async def save() -> None:
            value = await publish()
            if not value:
                raise ValueError(f"Empty publication for {step}")
            _ = path.write_text(value, encoding="utf-8")

        await self.once(step, save)
        return path.read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def shared_setup() -> SharedSetup:
    return SharedSetup(Path(os.environ[RESOURCE_DIR]))
