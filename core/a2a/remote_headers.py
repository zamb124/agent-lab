"""Configured external A2A headers, preserved across worker boundaries."""

from pydantic import TypeAdapter

from core.secrets.crypto import decrypt_secret, encrypt_secret
from core.types import JsonValue

_HEADERS = TypeAdapter(dict[str, str])


def seal_remote_headers(headers: dict[str, str] | None) -> str:
    return encrypt_secret(_HEADERS.dump_json(headers or {}).decode())


def open_remote_headers(encrypted: JsonValue) -> dict[str, str] | None:
    """None denotes platform routing. Even an empty external header map stays external."""
    if encrypted is None:
        return None
    if not isinstance(encrypted, str):
        raise ValueError("Encrypted A2A headers must be a string")
    return _HEADERS.validate_json(decrypt_secret(encrypted), strict=True)
