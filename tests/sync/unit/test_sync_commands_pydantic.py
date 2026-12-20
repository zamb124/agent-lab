"""Валидация payload-моделей операций Sync (без БД).

Транспорт фрейма WS — единый платформенный command-router
(`core.websocket.command_router`), формат `{ request_id, type, payload }`
проверяется в `tests/sync/api/test_sync_websocket.py`. Здесь — только
Pydantic payload-модели из `apps.sync.realtime.operations`.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from apps.sync.models.calls import CallsJoinAcceptPayload
from apps.sync.models.channels import ChannelCreate
from apps.sync.realtime.operations import (
    CallsRecordingStartPayload,
    ChannelsTypingPayload,
)


def test_channels_create_payload_requires_type() -> None:
    """Без `type` payload не валидируется (zero-fallback canon)."""
    with pytest.raises(ValidationError):
        _ = ChannelCreate.model_validate({})


@pytest.mark.parametrize("field", ["namespace", "name"])
@pytest.mark.parametrize("value", [None, "", "  "])
def test_topic_requires_nonempty_fields(field: str, value: str | None) -> None:
    payload = {"type": "topic", "name": "t", "namespace": "default"}
    if value is None:
        del payload[field]
    else:
        payload[field] = value
    with pytest.raises(ValidationError, match=f"topic requires {field}"):
        _ = ChannelCreate.model_validate(payload)


def test_topic_with_namespace_and_name() -> None:
    p = ChannelCreate.model_validate({"type": "topic", "name": "t", "namespace": "default"})
    assert p.namespace == "default"


def test_channels_typing_payload_valid() -> None:
    p = ChannelsTypingPayload.model_validate({"channel_id": "ch1", "typing": False})
    assert p.channel_id == "ch1"
    assert p.typing is False
    assert p.thread_id is None


def test_channels_typing_payload_missing_channel_raises() -> None:
    with pytest.raises(ValidationError):
        _ = ChannelsTypingPayload.model_validate({"typing": True})


def test_calls_recording_start_payload_valid() -> None:
    p = CallsRecordingStartPayload.model_validate({"call_id": "call1"})
    assert p.call_id == "call1"


def test_calls_recording_start_payload_missing_call_id_raises() -> None:
    with pytest.raises(ValidationError):
        _ = CallsRecordingStartPayload.model_validate({})


def test_calls_join_accept_payload_body_guest_name() -> None:
    p = CallsJoinAcceptPayload.model_validate(
        {"link_token": "tok", "body": {"guest_name": "Alice"}}
    )
    assert p.body is not None
    assert p.body.guest_name == "Alice"


def test_calls_join_accept_payload_registered_no_body() -> None:
    p = CallsJoinAcceptPayload.model_validate({"link_token": "tok"})
    assert p.body is None
