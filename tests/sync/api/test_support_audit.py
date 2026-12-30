"""Чтение в обе стороны и восстановление больше одной страницы с совпадающими метками времени."""

from datetime import timedelta
from uuid import uuid4

import pytest

from apps.sync.backfill_support import backfill_support_channels
from apps.sync.models.message import SyncMessage
from apps.sync.models.threads import SyncThread
from apps.sync.services.support_audit import SupportAudit
from core.utils.time import utcnow
from core.worktracker.models import (
    QueueAssignment,
    SyncMessageLink,
    SystemActor,
    WorkItem,
    WorkItemState,
)
from core.worktracker.service import WorkItemService
from tests.sync.conftest import require_sync_di

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(120)]


async def test_verification_requires_full_inventory():
    with pytest.raises(ValueError, match="inventory"):
        await backfill_support_channels(verify=True, after="one")
    with pytest.raises(ValueError, match="inventory"):
        await backfill_support_channels(verify=True, limit=1)
    with pytest.raises(ValueError, match="batch_size"):
        await SupportAudit.inspect(batch_size=0)


async def test_inventory_and_recovery_span_multiple_pages(sync_client, sync_auth_headers, sync_user_id, company_id):
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers,
    )).raise_for_status().json()["channel_id"]
    registration = require_sync_di().support_registration
    queue = await registration.ensure_queue()
    prefix = uuid4().hex
    ids = [f"{prefix}{n:03}" for n in range(102)]
    clock = utcnow()
    # Записи за границей прохода не должен изменить фоновый процесс.
    future = clock + timedelta(days=1)
    orphan = WorkItem(
        work_item_id=f"wi_{prefix}", company_id="system", title="orphan", created_by=SystemActor(),
        queue_only=True, created_at=clock, updated_at=clock, assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
        links=[SyncMessageLink(channel_id=channel, message_id=ids[-1], requester_user_id=sync_user_id)],
    )
    before = await SupportAudit.inspect()
    try:
        _ = await SyncMessage.objects.bulk_create([
            SyncMessage(message_id=mid, company_id=company_id, channel_id=channel, sender_user_id=sync_user_id,
                        status="sent", sent_at=clock) for mid in ids
        ], batch_size=100)
        _ = await SyncThread.objects.bulk_create([
            SyncThread(thread_id=mid, company_id=company_id, channel_id=channel, root_message_id=mid,
                       created_by_user_id=sync_user_id, created_at=future, is_support_question=True)
            for mid in ids[:-1]
        ], batch_size=100)
        await WorkItem.create(orphan)
        audit = await SupportAudit.inspect(batch_size=37)
        assert audit.questions == before.questions + 101
        assert audit.roots_without_question == before.roots_without_question + 1
        assert audit.issues["missing_work_item"] == before.issues["missing_work_item"] + 101
        assert audit.issues["orphan_work_item"] == before.issues["orphan_work_item"] + 1
        assert audit.issues["noncanonical_id"] == before.issues["noncanonical_id"] + 1
        assert audit.oldest_unconfirmed_at is not None
        assert await SyncThread.objects.filter(thread_id__in=ids, registered_at__isnull=True).count() == 101
        assert await WorkItem.delete_in_company("system", orphan.work_item_id)
        _ = await SyncThread.objects.filter(thread_id__in=ids).update(created_at=clock)
        await registration.reconcile()
        saved = await SyncThread.get_many(ids)
        assert len(saved) == 101 and all(row.registered_at for row in saved.values())
        # Два обновления состояния пропущены при уже подтверждённой регистрации.
        roots = [ids[0], ids[100]]
        stale = clock - timedelta(days=2)
        _ = await SyncThread.objects.filter(thread_id__in=roots).update(
            support_updated_at=stale, support_state=WorkItemState.BLOCKED,
        )
        cursor = ""
        seen = set()
        while True:
            cursor = await registration.reconcile_states(after=cursor, limit=37)
            if not cursor:
                break
            assert cursor not in seen
            seen.add(cursor)
        assert len(seen) >= 2
        repaired = await SyncThread.get_many(roots)
        assert len(repaired) == 2
        for row in repaired.values():
            key = WorkItemService.source_id("system", registration.source(row))
            item = await WorkItem.require_in_company("system", key)
            assert row.support_updated_at == item.updated_at and row.support_state == item.state
            assert not registration.matches_destination(row, item.model_copy(update={"queue_only":False}))
            assert not registration.matches_destination(row, item.model_copy(update={"work_item_id":"other"}))
            assert not registration.matches_destination(row, item.model_copy(update={"links":[]}))
            assert not registration.matches_destination(row.model_copy(update={"created_by_user_id":"other"}), item)
            assert not await SyncThread.apply_support_state(row.thread_id, WorkItemState.BLOCKED, stale)
        with pytest.raises(ValueError, match="limit"):
            await registration.reconcile_states(after="", limit=0)
        after = await SupportAudit.inspect(batch_size=37)
        assert after.chat_items >= before.chat_items + 101
        for issue in ("missing_work_item", "orphan_work_item", "noncanonical_id", "state_mismatch", "invalid_destination"):
            assert after.issues[issue] <= before.issues[issue], issue
    finally:
        _ = await WorkItem.delete_in_company("system", orphan.work_item_id)
        threads = await SyncThread.get_many(ids)
        keys = [WorkItemService.source_id("system", registration.source(t)) for t in threads.values()]
        if keys:
            _ = await WorkItem.objects.filter(work_item_id__in=keys).delete()
        _ = await SyncThread.objects.filter(thread_id__in=ids).delete()
        _ = await SyncMessage.objects.filter(message_id__in=ids).delete()
