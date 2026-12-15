"""Модели детекта и манифеста sandbox.toml для code_agent."""

from __future__ import annotations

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


class SandboxTomlRuntime(StrictBaseModel):
    apt: list[str] = Field(default_factory=list)


class SandboxTomlBuild(SandboxTomlRuntime):
    steps: list[list[str]] = Field(default_factory=list, max_length=64)
    outputs: list[str] = Field(default_factory=list, max_length=10_000)


class SandboxToml(StrictBaseModel):
    language: GuestLanguage | None = None
    build: SandboxTomlBuild = Field(default_factory=SandboxTomlBuild)
    runtime: SandboxTomlRuntime = Field(default_factory=SandboxTomlRuntime)
    invoke: SandboxTomlInvoke = Field(default_factory=SandboxTomlInvoke)
