"""Детерминированное хеширование для workflow-проекций."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

from core.types import JsonObject, require_json_object

if TYPE_CHECKING:
    from apps.flows.src.state.execution_state import ExecutionState


def projection_json(state: ExecutionState) -> JsonObject:
    """Единое представление состояния для записи, воспроизведения и хеша."""
    excluded = {"flow_config"}
    # Ход без привязки к рабочей папке не содержит ревизию. Явный "unbound" значим.
    if state.workspace_revision is None:
        excluded.add("workspace_revision")
    payload = state.model_dump(mode="json", exclude=excluded)
    return require_json_object(payload, "ExecutionState")


def canonical_json(value: JsonObject) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def hash_state_json(value: JsonObject) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
