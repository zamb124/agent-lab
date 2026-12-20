"""Модели детекта и манифеста sandbox.toml для code_agent."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from core.models.base import StrictBaseModel
from core.sandbox.guest.models import GuestInvokeKind, GuestLanguage

SANDBOX_TOML_NAME = "sandbox.toml"
APT_PACKAGE_MAX_COUNT = 64


class ComposerJson(BaseModel):
    """Подмножество composer.json: bin — декларативные executables пакета.

    BaseModel, не Strict: composer.json несёт десятки необязательных полей.
    """

    bin: list[str] = Field(default_factory=list)


class SandboxTomlInvoke(StrictBaseModel):
    bootstrap: bool = Field(default=False, strict=True)
    cpu_seconds: int = Field(default=120, gt=0, strict=True)
    output_bytes: int = Field(default=1 << 20, gt=0, strict=True)
    input: Literal["argv_text", "stdin_json"] = "argv_text"
    output: Literal["json", "text"] = "json"
    argv: list[str] | None = None
    kind: GuestInvokeKind | None = None
    listen_port: int | None = Field(default=None, ge=1, le=65535)


class SandboxPackage(StrictBaseModel):
    url: str = Field(min_length=1, max_length=2048)
    size: int = Field(gt=0, strict=True)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class SandboxPackages(StrictBaseModel):
    dependencies: dict[str, SandboxPackage] = Field(default_factory=dict, max_length=1024)
    apt: list[str] = Field(default_factory=list)
    executables: list[str] = Field(default_factory=list)


class LockfileName(StrEnum):
    UV = "uv.lock"
    NPM = "package-lock.json"
    CARGO = "Cargo.lock"
    BUNDLER = "Gemfile.lock"

    @property
    def language(self) -> GuestLanguage:
        match self:
            case LockfileName.UV:
                return GuestLanguage.PYTHON
            case LockfileName.NPM:
                return GuestLanguage.NODE
            case LockfileName.CARGO:
                return GuestLanguage.RUST
            case LockfileName.BUNDLER:
                return GuestLanguage.RUBY


class SandboxLockfile(StrictBaseModel):
    file: LockfileName
    roots: list[str] | None = Field(default=None, min_length=1, max_length=1024)

    @property
    def language(self) -> GuestLanguage:
        return LockfileName(self.file).language


class SandboxTomlBuild(SandboxPackages):
    lock: SandboxLockfile | None = None
    steps: list[list[str]] = Field(default_factory=list, max_length=64)
    outputs: list[str] = Field(default_factory=list, max_length=10_000)


class SandboxToml(StrictBaseModel):
    language: GuestLanguage | None = None
    build: SandboxTomlBuild = Field(default_factory=SandboxTomlBuild)
    runtime: SandboxPackages = Field(default_factory=SandboxPackages)
    invoke: SandboxTomlInvoke = Field(default_factory=SandboxTomlInvoke)
