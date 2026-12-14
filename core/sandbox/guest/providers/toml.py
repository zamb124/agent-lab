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
    unknown = set(parsed) - {"language", "build", "runtime", "invoke"}
    if unknown:
        raise ValueError(f"{SANDBOX_TOML_NAME} unknown keys: {sorted(unknown)}")
    try:
        manifest = SandboxToml.model_validate(parsed)
    except ValueError as exc:
        raise ValueError(f"{SANDBOX_TOML_NAME} is invalid: {exc}") from exc
    _validate_apt(manifest.build.apt, "build")
    _validate_apt(manifest.runtime.apt, "runtime")
    _validate_build(manifest)
    _validate_invoke(manifest)
    return manifest


def _validate_build(manifest: SandboxToml) -> None:
    steps, outputs = manifest.build.steps, manifest.build.outputs
    if bool(steps) != bool(outputs):
        raise ValueError("build.steps and build.outputs must be declared together")
    for command in steps:
        if not command or any(not item.strip() or "\x00" in item for item in command):
            raise ValueError("build.steps requires nonempty command arguments")
    if len(outputs) != len(set(outputs)):
        raise ValueError("duplicate build.outputs")
    for name in outputs:
        if (
            not name or "\\" in name or "\x00" in name or name.startswith(".linnex-")
            or any(part in ("", ".", "..") or part.startswith(".wh.") for part in name.split("/"))
        ):
            raise ValueError(f"invalid build.outputs path {name!r}")


def _validate_apt(apt: list[str], section: str) -> None:
    if len(apt) > APT_PACKAGE_MAX_COUNT:
        raise ValueError(
            f"{SANDBOX_TOML_NAME} {section}.apt exceeds {APT_PACKAGE_MAX_COUNT} packages"
        )
    for package in apt:
        if _APT_PACKAGE_RE.fullmatch(package) is None:
            raise ValueError(f"{SANDBOX_TOML_NAME} invalid apt package name: {package!r}")


def _validate_invoke(manifest: SandboxToml) -> None:
    if manifest.invoke.kind == "a2a" and manifest.invoke.model_fields_set & {"input", "output"}:
        raise ValueError(f"{SANDBOX_TOML_NAME} input and output require a CLI program")
    argv = manifest.invoke.argv
    if argv is not None:
        if len(argv) == 0:
            raise ValueError(f"{SANDBOX_TOML_NAME} invoke.argv must not be empty")
        for item in argv:
            if item.strip() == "" or "\x00" in item:
                raise ValueError(
                    f"{SANDBOX_TOML_NAME} invoke.argv items must be non-empty strings"
                )
    if manifest.invoke.kind == "a2a" and manifest.invoke.listen_port is None:
        raise ValueError(f"{SANDBOX_TOML_NAME} invoke.listen_port is required for a2a")
