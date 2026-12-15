"""Сборка программы из снимка проекта и локальных окружений по digest."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import tempfile
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Literal, Protocol, Self

from pydantic import Field

from core.context.scope import require_active_company_id
from core.models.base import StrictBaseModel
from core.sandbox.guest.providers.models import SANDBOX_TOML_NAME, SandboxToml
from core.sandbox.guest.providers.toml import parse_sandbox_toml
from core.sandbox.program import Architecture, Digest, ProgramStore, program_scope
from core.sandbox.registry import SandboxProgram

_TASK = ".linnex-task.json"
_SHIM = ".linnex-shim"
_MAX_OUTPUT_BYTES = 64 << 20


class ProgramAttempt(Protocol):
    """Готовая попытка принимает только одно назначение."""

    @property
    def result_received(self) -> bool: ...

    async def assign(
        self, payload: bytes, *, call: Callable[[bytes], Awaitable[bytes]] | None = None
    ) -> bytes: ...


class ProgramWorker(Protocol):
    """Доверенная граница доставки и выполнения на узле компании."""

    @property
    def scope(self) -> str: ...

    async def installed(self, digest: str) -> bool: ...

    async def install(self, archive: Path) -> None: ...

    def reserve(
        self, digest: str, *, build: bool, timeout: int
    ) -> AbstractAsyncContextManager[ProgramAttempt]: ...


class Environment(StrictBaseModel):
    """Установленные пакеты и образ фиксируются владельцем окружения."""

    digest: Digest
    packages: frozenset[str]


class BuildEnvironment(StrictBaseModel):
    architecture: Architecture
    runtime: Environment
    builder: Environment | None = None
    shim_digest: Digest


class _BuildTask(StrictBaseModel):
    kind: Literal["build"] = "build"
    steps: list[list[str]]
    outputs: list[str]


class _CliTask(StrictBaseModel):
    bootstrap: bool
    cpu_seconds: int
    output_bytes: int
    kind: Literal["cli"] = "cli"
    argv: list[str]
    input: Literal["argv_text", "stdin_json"]
    output: Literal["json", "text"]


class _A2aTask(StrictBaseModel):
    kind: Literal["a2a"] = "a2a"
    argv: list[str]
    listen_port: int = Field(ge=1, le=65535)


class _Artifact(StrictBaseModel):
    files: dict[str, str] = Field(min_length=1, max_length=10_000)
    executables: list[str] = Field(max_length=10_000)


def _require_packages(image: Environment, requested: list[str]) -> None:
    missing = set(requested) - image.packages
    if missing:
        raise ValueError(f"unresolved packages: {sorted(missing)}")


def _source_digest(files: Mapping[str, bytes]) -> str:
    snapshot = hashlib.sha256()
    for name, content in sorted(files.items()):
        path = name.encode()
        snapshot.update(len(path).to_bytes(8, "big"))
        snapshot.update(path)
        snapshot.update(hashlib.sha256(content).digest())
    return "sha256:" + snapshot.hexdigest()


async def deliver_image(
    store: ProgramStore, worker: ProgramWorker, digest: Digest, architecture: Architecture,
) -> None:
    """Переносит проверенный OCI из хранилища компании в пустой кэш узла."""
    if store.scope != worker.scope:
        raise ValueError("worker belongs to another company")
    if await worker.installed(digest):
        return
    with tempfile.TemporaryDirectory() as workspace:
        archive = Path(workspace) / "program.tar"
        await asyncio.to_thread(store.export, digest, archive, architecture=architecture)
        await worker.install(archive)
        if not await worker.installed(digest):
            raise RuntimeError("program is unavailable after installation")


class ProgramBuild:
    """Ни один шаг сборки не исполняется процессом, владеющим хранилищем."""

    def __init__(
        self,
        store: ProgramStore,
        environment: BuildEnvironment,
        *,
        is_function: bool = False,
        shim: bytes,
        files: Mapping[str, bytes],
    ) -> None:
        if not shim or "sha256:" + hashlib.sha256(shim).hexdigest() != environment.shim_digest:
            raise ValueError("invalid guest shim digest")
        if any(path.startswith(".linnex-") for path in files):
            raise ValueError("reserved program file")
        if SANDBOX_TOML_NAME not in files:
            raise ValueError("sandbox.toml required")
        self._is_function: bool = is_function
        self._source: dict[str, bytes] = dict(files)
        self._source_digest: str = _source_digest(self._source)
        self._store: ProgramStore = store
        self._environment: BuildEnvironment = environment.model_copy(deep=True)
        self._shim: bytes = shim
        self._recipe: SandboxToml = parse_sandbox_toml(self._source.pop(SANDBOX_TOML_NAME))
        invoke = self._recipe.invoke
        if not invoke.argv:
            raise ValueError("expected explicit invoke.argv")
        if invoke.bootstrap and (
            not is_function or invoke.kind != "cli" or invoke.input != "stdin_json" or invoke.output != "json"
        ):
            raise ValueError("bootstrap requires a platform SDK launcher")
        self._task: _CliTask | _A2aTask
        if invoke.kind == "a2a" and invoke.listen_port is not None:
            self._task = _A2aTask(argv=invoke.argv, listen_port=invoke.listen_port)
        elif invoke.kind == "cli" and invoke.listen_port is None:
            self._task = _CliTask(
                argv=invoke.argv, input=invoke.input, output=invoke.output,
                bootstrap=invoke.bootstrap, cpu_seconds=invoke.cpu_seconds, output_bytes=invoke.output_bytes,
            )
        else:
            raise ValueError("expected explicit CLI or A2A program")
        _require_packages(environment.runtime, self._recipe.runtime.apt)
        if self._recipe.build.steps:
            if environment.builder is None:
                raise ValueError("builder environment required")
            _require_packages(environment.builder, self._recipe.build.apt)
        else:
            _require_packages(environment.runtime, self._recipe.build.apt)

    @classmethod
    def from_directory(
        cls, root: Path, store: ProgramStore, files: Mapping[str, bytes], *, is_function: bool = False,
    ) -> Self:
        environment = BuildEnvironment.model_validate_json((root / "environment.json").read_bytes())
        return cls.from_environment(root, environment, store, files, is_function=is_function)

    @classmethod
    def from_environment(
        cls, root: Path, environment: BuildEnvironment, store: ProgramStore, files: Mapping[str, bytes],
        *, is_function: bool = False,
    ) -> Self:
        arch = environment.architecture
        job = cls(store, environment, is_function=is_function, shim=(root / f"task-{arch}").read_bytes(), files=files)
        runtime = environment.runtime.digest
        store.ensure_base(root / "runtime.tar", digest=runtime, architecture=arch)
        if environment.builder is not None and environment.builder.digest != runtime:
            store.ensure_base(root / "builder.tar", digest=environment.builder.digest, architecture=arch)
        return job

    @property
    def scope(self) -> str:
        return self._store.scope

    async def install(self, worker: ProgramWorker, digest: Digest) -> None:
        await deliver_image(self._store, worker, digest, self._environment.architecture)

    @property
    def build_key(self) -> str:
        environment = self._environment
        inputs = [
            self._source_digest, self._is_function, environment.architecture, environment.runtime.digest,
            environment.builder.digest if environment.builder is not None else None,
            environment.shim_digest, self._task.model_dump_json(),
        ]
        return "sha256:" + hashlib.sha256(json.dumps(inputs, separators=(",", ":")).encode()).hexdigest()

    async def deploy(self, worker: ProgramWorker, *, timeout: int) -> str:
        builder = await asyncio.to_thread(self.prepare)
        artifact = None
        if builder is not None:
            await self.install(worker, builder)
            async with worker.reserve(builder, build=True, timeout=timeout) as attempt:
                artifact = await attempt.assign(b"")
        digest = await asyncio.to_thread(self.assemble, artifact)
        await self.install(worker, digest)
        return digest

    def publication(self, digest: str) -> SandboxProgram:
        """Фиксирует происхождение установленного образа и проверяет весь граф OCI."""
        company_id = require_active_company_id()
        if self._store.scope != program_scope(company_id):
            raise ValueError("program store belongs to another company")
        environment = self._environment
        size = self._store.image_bytes(digest, architecture=environment.architecture)
        key = self.build_key
        return SandboxProgram(
            is_function=self._is_function,
            company_id=company_id,
            program_id=SandboxProgram.identity(key),
            build_key=key,
            source_digest=self._source_digest,
            manifest_digest=digest,
            runtime_digest=environment.runtime.digest,
            builder_digest=environment.builder.digest if environment.builder is not None else None,
            shim_digest=environment.shim_digest,
            architecture=environment.architecture,
            image_bytes=size,
        )

    def _compose(
        self,
        image: Environment,
        task: _BuildTask | _CliTask | _A2aTask,
        files: dict[str, bytes],
        executables: frozenset[str],
    ) -> str:
        raw = task.model_dump_json().encode()
        if len(raw) > 1 << 20:
            raise ValueError("task manifest too large")
        return self._store.compose(
            base_digest=image.digest,
            architecture=self._environment.architecture,
            files={**files, _TASK: raw, _SHIM: self._shim},
            executables=executables | {_SHIM},
            argv=[f"/src/{_SHIM}", "--task"],
        )

    def prepare(self) -> str | None:
        """Возвращает образ компилятора, когда рецепт содержит команды сборки."""
        build = self._recipe.build
        if not build.steps:
            return None
        builder = self._environment.builder
        if builder is None:
            raise ValueError("builder environment required")
        task = _BuildTask(steps=build.steps, outputs=build.outputs)
        return self._compose(builder, task, self._source, frozenset())

    def assemble(self, artifact: bytes | None) -> str:
        """В опубликованный runtime попадают только явно объявленные результаты."""
        outputs = self._recipe.build.outputs
        if not outputs:
            if artifact is not None:
                raise ValueError("unexpected build output")
            return self._compose(self._environment.runtime, self._task, self._source, frozenset())
        if artifact is None or len(artifact) > 2 * _MAX_OUTPUT_BYTES:
            raise ValueError("missing or oversized build output")
        built = _Artifact.model_validate_json(artifact)
        if set(built.files) != set(outputs) or not set(built.executables).issubset(built.files):
            raise ValueError("build output differs from declared files")
        files = {name: base64.b64decode(data, validate=True) for name, data in built.files.items()}
        if sum(map(len, files.values())) > _MAX_OUTPUT_BYTES:
            raise ValueError("oversized build output")
        return self._compose(
            self._environment.runtime, self._task, files, frozenset(built.executables)
        )
