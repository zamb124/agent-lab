"""Публикация доменного UI-события networkle/task/updated."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pytest import MonkeyPatch

from apps.networkle.models.task import NetworkleTask
from apps.networkle.services import networkle_task_broadcast as broadcast_mod
from tests.networkle.e2e._json_helpers import object_dict


@pytest.mark.asyncio
async def test_broadcast_networkle_task_updated_for_user_payload(
    monkeypatch: MonkeyPatch,
) -> None:
    recorded: list[tuple[str, str, dict[str, object]]] = []

    async def _capture(**kwargs: object) -> None:
        user_id = kwargs.get("user_id")
        event_type = kwargs.get("type")
        payload = kwargs.get("payload")
        if not isinstance(user_id, str) or not isinstance(event_type, str):
            raise AssertionError("publish_event_to_user mock: expected user_id, type")
        recorded.append((user_id, event_type, object_dict(payload, field="payload")))

    monkeypatch.setattr(broadcast_mod, "publish_event_to_user", _capture)

    row = NetworkleTask(
        task_id="task_ws_test_1",
        task_type="note_analyze",
        status="running",
        stage="reading_attachments",
        progress_pct=15,
        error_message=None,
        payload={"note_id": "note_1"},
        taskiq_task_id=None,
        cancel_requested=False,
        company_id="company_1",
        namespace="default",
        user_id="user_1",
        started_at=datetime.now(timezone.utc),
        completed_at=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    await broadcast_mod.broadcast_networkle_task_updated_for_user(user_id="user_1", row=row)

    assert len(recorded) == 1
    uid, event_type, payload = recorded[0]
    assert uid == "user_1"
    assert event_type == "networkle/task/updated"
    task = object_dict(payload.get("task"), field="task")
    assert task["task_id"] == "task_ws_test_1"
    assert task["task_type"] == "note_analyze"
    assert task["status"] == "running"
    task_data = object_dict(task.get("payload"), field="payload")
    assert task_data["note_id"] == "note_1"
