"""Потерянное подтверждение публикации и повтор за пределами срока хранения квитанции."""

from datetime import timedelta
from uuid import uuid4

import pytest
from oxyde import atomic

from apps.sync.models.threads import SyncThread
from apps.sync.services.support_audit import SupportAudit
from core.lanes import LaneCommit, expire_cutoff, expire_lane_commits, relay_cutoff
from tests.sync.conftest import require_sync_di

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(120)]


async def test_question_relay_and_expired_receipt(sync_client, sync_auth_headers, company_id):
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers,
    )).raise_for_status().json()["channel_id"]
    root = (await sync_client.post(
        f"/sync/api/v1/channels/{channel}/messages", headers=sync_auth_headers,
        json={"local_id": uuid4().hex, "contents": [{"type": "text/plain", "data": {"body": "Recovery"}, "order": 0}]},
    )).raise_for_status().json()
    question = await SyncThread.get(root["support_thread_id"])
    assert question is not None
    registration = require_sync_di().support_registration
    item = await registration.register(question)
    chat = await LaneCommit.by_idempotency_key(company_id, f"support:{question.root_message_id}", using="sync")
    source_key = f"source:{item.work_item_id}"
    task = await LaneCommit.by_idempotency_key("system", source_key, using="worktracker")
    assert chat and task
    receipts = {"sync": chat, "worktracker": task}
    for database, row in receipts.items():
        assert row.published_at and row.events
        # До commit другие воркеры не видят потерянное подтверждение.
        async with atomic(using=database):
            assert await LaneCommit.objects.filter(lane_commit_id=row.lane_commit_id).update(
                using=database, published_at=None, created_at=relay_cutoff() - timedelta(seconds=10),
            ) == 1
            assert (await SupportAudit.inspect()).issues[f"{database}_publication_pending"] == 1

    await registration.recover_publications()
    confirmed = {}
    audit = await SupportAudit.inspect()
    for database, row in receipts.items():
        restored = await LaneCommit.by_lane_commit_id(row.lane_commit_id, using=database)
        assert restored and restored.published_at and restored.events == row.events
        assert audit.issues[f"{database}_publication_pending"] == 0
        confirmed[database] = restored.published_at
    await registration.recover_publications()
    for database, row in receipts.items():
        stable = await LaneCommit.by_lane_commit_id(row.lane_commit_id, using=database)
        assert stable and stable.published_at == confirmed[database]

    past = expire_cutoff() - timedelta(days=1)
    assert await LaneCommit.objects.filter(lane_commit_id=task.lane_commit_id).update(
        using="worktracker", published_at=past, created_at=past,
    ) == 1
    _ = await expire_lane_commits(using="worktracker", published_before=expire_cutoff())
    assert await LaneCommit.by_lane_commit_id(task.lane_commit_id, using="worktracker") is None
    stale = question.model_copy(update={"registered_at": None, "response_pending": False})
    replay = await registration.register(stale)
    assert replay.work_item_id == item.work_item_id and replay.created_at == item.created_at
    assert replay.links == item.links
    newest = await LaneCommit.by_idempotency_key("system", source_key, using="worktracker")
    assert newest and newest.lane_commit_id != task.lane_commit_id and newest.published_at
    assert newest.events == []
