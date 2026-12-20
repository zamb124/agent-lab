"""Профили CLI с идентификатором учётной записи в системном хранилище."""

from __future__ import annotations

import json
import os
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from platform_sdk import oauth
from platform_sdk.errors import usage_error

_CONTEXTS_ENV = "PLATFORM_CONFIG"


@dataclass(frozen=True)
class PlatformContext:
    name: str
    host: str
    api_key: str = field(repr=False)
    company_subdomain: str
    oauth_account: str | None = None


class StoredContext(BaseModel):
    """Один контекст в profiles.toml."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    host: str = Field(min_length=1)
    oauth_account: str = Field(pattern="^[0-9a-f]{32}$")

    @field_validator("host")
    @classmethod
    def normalize_host(cls, value: str) -> str:
        return oauth.origin(value)


class ContextsFile(BaseModel):
    """Файл ~/.config/platform/profiles.toml."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    current: str
    contexts: dict[str, StoredContext]


def contexts_path() -> Path:
    override = os.environ.get(_CONTEXTS_ENV, "")
    if override != "":
        return Path(override)
    return Path.home() / ".config" / "platform" / "profiles.toml"


def load_context(name: str | None = None, *, expected_host: str | None = None) -> PlatformContext:
    env_host = os.environ.get("PLATFORM_HOST", "")
    env_key = os.environ.get("PLATFORM_API_KEY", "")
    if name is None and env_host != "" and env_key != "":
        host = _normalize_host(env_host)
        return PlatformContext(
            name="env",
            host=host,
            api_key=env_key,
            company_subdomain=_subdomain(host),
        )
    document = _read_file(contexts_path())
    selected_name = document.current if name is None else name
    if not selected_name:
        raise usage_error("Choose a company with `platform context-use <name>`")
    selected = document.contexts.get(selected_name)
    if selected is None:
        raise usage_error(f"Context {selected_name!r} is not in {contexts_path()}")
    if expected_host is not None and selected.host != expected_host:
        raise usage_error(f"Profile {selected_name!r} belongs to another company. Pass --name.")
    credential = oauth.access_token(
        oauth.vault(), selected.host, selected.oauth_account, contexts_path().parent
    )
    return PlatformContext(
        name=selected_name,
        host=selected.host,
        api_key=credential,
        oauth_account=selected.oauth_account,
        company_subdomain=_subdomain(selected.host),
    )


def save_context(name: str, profile: StoredContext) -> Path:
    path = contexts_path()
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    document = _read_file(path) if path.is_file() else ContextsFile(current=name, contexts={})
    if name in document.contexts:
        raise usage_error(f"Profile {name!r} already exists. Sign out first or pass --name.")
    document.contexts[name] = profile
    _write_file(path, document.model_copy(update={"current": name}))
    return path


def logout(name: str | None) -> str:
    path = contexts_path()
    document = _read_file(path)
    selected = document.current if name is None else name
    profile = document.contexts.get(selected)
    if profile is None:
        raise usage_error(f"Context {selected!r} is not in {path}")
    oauth.revoke(oauth.vault(), profile.host, profile.oauth_account, path.parent)
    del document.contexts[selected]
    if not document.contexts:
        path.unlink()
    else:
        if document.current == selected:
            document.current = ""
        _write_file(path, document)
    return selected


def list_contexts() -> tuple[str, list[str]]:
    path = contexts_path()
    if not path.is_file():
        return "", []
    document = _read_file(path)
    return document.current, sorted(document.contexts)


def use_context(name: str) -> None:
    path = contexts_path()
    if not path.is_file():
        raise usage_error(f"No contexts file at {path}")
    document = _read_file(path)
    if name not in document.contexts:
        raise usage_error(f"Context {name!r} does not exist")
    _write_file(path, document.model_copy(update={"current": name}))


def _write_file(path: Path, document: ContextsFile) -> None:
    file = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False)
    pending_profile = Path(file.name)
    try:
        with file:
            _ = file.write(_render(document))
            file.flush()
            os.fsync(file.fileno())
        _ = pending_profile.replace(path)
    finally:
        pending_profile.unlink(missing_ok=True)


def _read_file(path: Path) -> ContextsFile:
    if not path.is_file():
        raise usage_error("No platform context. Run `platform login --host <subdomain.apex>`")
    try:
        loaded = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError:
        raise usage_error(f"Invalid context file at {path}") from None
    try:
        return ContextsFile.model_validate(loaded)
    except ValidationError:
        raise usage_error(f"Invalid context file at {path}") from None


def _render(document: ContextsFile) -> str:
    lines = [f"current = {_toml_string(document.current)}", ""]
    for name in sorted(document.contexts):
        entry = document.contexts[name]
        lines.append(f"[contexts.{_toml_key(name)}]")
        lines.append(f"host = {_toml_string(entry.host)}")
        lines.append(f"oauth_account = {_toml_string(entry.oauth_account)}")
        lines.append("")
    return "\n".join(lines)


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _toml_key(name: str) -> str:
    if name.isascii() and name.isidentifier():
        return name
    return _toml_string(name)


def _normalize_host(host: str) -> str:
    value = host.strip().rstrip("/")
    if value.startswith("http://") or value.startswith("https://"):
        return value
    return f"https://{value}"


def _subdomain(host: str) -> str:
    bare = host.strip().removeprefix("https://").removeprefix("http://").split("/")[0]
    return bare.split(".")[0]
