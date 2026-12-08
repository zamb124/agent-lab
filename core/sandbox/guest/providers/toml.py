"""Парсинг и валидация sandbox.toml — декларативного манифеста сборки гостя."""

from __future__ import annotations

import re
import tomllib

from core.sandbox.guest.providers.models import (
    APT_PACKAGE_MAX_COUNT,
    SANDBOX_TOML_NAME,
    SandboxToml,
)

_APT_PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9+.\-:]*$")


def parse_sandbox_toml(raw: bytes) -> SandboxToml:
    try:
        parsed = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"{SANDBOX_TOML_NAME} is not valid TOML: {exc}") from exc
    unknown = set(parsed) - {"language", "build", "invoke"}
    if unknown:
        raise ValueError(f"{SANDBOX_TOML_NAME} unknown keys: {sorted(unknown)}")
    try:
        manifest = SandboxToml.model_validate(parsed)
    except ValueError as exc:
        raise ValueError(f"{SANDBOX_TOML_NAME} is invalid: {exc}") from exc
    _validate_apt(manifest)
    _validate_invoke(manifest)
    return manifest


def _validate_apt(manifest: SandboxToml) -> None:
    apt = manifest.build.apt
    if len(apt) > APT_PACKAGE_MAX_COUNT:
        raise ValueError(
            f"{SANDBOX_TOML_NAME} build.apt exceeds {APT_PACKAGE_MAX_COUNT} packages"
        )
    for package in apt:
        if _APT_PACKAGE_RE.fullmatch(package) is None:
            raise ValueError(f"{SANDBOX_TOML_NAME} invalid apt package name: {package!r}")


def _validate_invoke(manifest: SandboxToml) -> None:
    argv = manifest.invoke.argv
    if argv is not None:
        if len(argv) == 0:
            raise ValueError(f"{SANDBOX_TOML_NAME} invoke.argv must not be empty")
        for item in argv:
            if item.strip() == "":
                raise ValueError(
                    f"{SANDBOX_TOML_NAME} invoke.argv items must be non-empty strings"
                )
    if manifest.invoke.kind == "a2a" and manifest.invoke.listen_port is None:
        raise ValueError(f"{SANDBOX_TOML_NAME} invoke.listen_port is required for a2a")
