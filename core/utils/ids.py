"""Идентификаторы сущностей платформы: ``<prefix>_<24 hex>``."""

import hashlib
import json
import uuid


def generate_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:24]}"


def request_entity_id(request_id: uuid.UUID, *scope: str) -> str:
    """One primary key per owner, actor, destination and creation request."""
    data = json.dumps([*scope, request_id.hex], separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()[:24]
