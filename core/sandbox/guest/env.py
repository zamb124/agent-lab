"""Переменные окружения программы. Имена платформы зарезервированы."""

from __future__ import annotations

import re

_GUEST_ENV_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")

_RESERVED_GUEST_ENV_KEYS = frozenset(
    {
        "PATH",
        "HOME",
        "XDG_CACHE_HOME",
        "LANG",
        "PYTHONUNBUFFERED",
        "PYTHONDONTWRITEBYTECODE",
        "PYTHONPATH",
        "PYTHONHOME",
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "CAPABILITY_URL",
        "GUEST_LISTEN_PORT",
    }
)

_RESERVED_GUEST_ENV_PREFIXES = ("OPENAI_", "CAPABILITY_", "PLATFORM_", "GUEST_")


def guest_env_key_is_valid(key: str) -> bool:
    return _GUEST_ENV_KEY_RE.fullmatch(key) is not None


def guest_env_key_is_reserved(key: str) -> bool:
    if key in _RESERVED_GUEST_ENV_KEYS:
        return True
    return any(key.startswith(prefix) for prefix in _RESERVED_GUEST_ENV_PREFIXES)


def validate_guest_env(guest_env: dict[str, str]) -> dict[str, str]:
    validated: dict[str, str] = {}
    for key, value in guest_env.items():
        if _GUEST_ENV_KEY_RE.fullmatch(key) is None:
            raise ValueError(
                f"guest_env key {key!r} must match {_GUEST_ENV_KEY_RE.pattern}"
            )
        if guest_env_key_is_reserved(key):
            raise ValueError(f"guest_env key {key!r} is reserved for the platform")
        if value.strip() == "":
            raise ValueError(f"guest_env {key} must be a non-empty string")
        validated[key] = value
    return validated
