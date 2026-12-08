"""Модели детекта и манифеста sandbox.toml фермы code_agent."""

from __future__ import annotations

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
    argv: list[str] | None = None
    kind: GuestInvokeKind | None = None
    listen_port: int | None = Field(default=None, ge=1, le=65535)


class SandboxTomlBuild(StrictBaseModel):
    apt: list[str] = Field(default_factory=list)


class SandboxToml(StrictBaseModel):
    language: GuestLanguage | None = None
    build: SandboxTomlBuild = Field(default_factory=SandboxTomlBuild)
    invoke: SandboxTomlInvoke = Field(default_factory=SandboxTomlInvoke)
