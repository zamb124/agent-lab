"""Проверка сохранности веток и границ ручной регистрации старых вопросов."""

import asyncio
from uuid import uuid4

import pytest

from apps.sync.models.message import SyncMessage
from apps.sync.models.messages import MessageContentModel
from apps.sync.models.threads import SyncThread
from core.utils.time import utcnow
from core.utils.tokens import get_token_service
from core.worktracker.models import SyncMessageLink
from tests.sync.api._helpers import create_topic_channel_via_http
from tests.sync.conftest import require_sync_di

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(120)]


@pytest.mark.parametrize("with_thread", [True, False])
async def test_register_old_question_once_keep_answers_and_address(
    sync_client, sync_auth_headers, sync_user_id, company_id, auth_headers_system_user2, with_thread, platform_events_listener, worktracker_di,
):
    di = require_sync_di()
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers,
    )).raise_for_status().json()["channel_id"]
    queue = await di.support_registration.ensure_queue()
    token = get_token_service().create_token(queue.owner_user_id, company_id="system")
    operator = {"Authorization": f"Bearer {token}"}
    api = f"/sync/api/v1/channels/{channel}"
    threads = "/sync/api/v1/threads/"
    content = {"type": "text/plain", "data": {"body": "before-registration"}, "order": 0}
    root = await SyncMessage.create_with_contents(
        message_id=uuid4().hex, company_id=company_id, channel_id=channel, sender_user_id=sync_user_id,
        thread_id=None, parent_message_id=None, status="sent", sent_at=utcnow(),
        contents=[MessageContentModel.model_validate(content)],
    )
    body = {"root_message_id": root.message_id}

    async def read(headers):
        result = await sync_client.get(f"{api}/messages", headers=headers)
        return next(m for m in result.raise_for_status().json()["items"] if m["message_id"] == root.message_id)

    async def register(headers):
        return await sync_client.post(threads, headers=headers, json={**body, "register_question": True})

    assert (await read(operator))["can_register_question"]
    for forbidden in (sync_auth_headers, auth_headers_system_user2):
        assert not (await read(forbidden))["can_register_question"]
        assert (await register(forbidden)).status_code == 403
    original = None
    if with_thread:
        original = (await sync_client.post(threads, headers=sync_auth_headers, json=body)).raise_for_status().json()
        reply = await sync_client.post(
            f"{api}/messages", headers=sync_auth_headers, json={
                "thread_id": original["thread_id"], "contents": [{**content, "data": {"body": "details"}}],
            },
        )
        assert reply.status_code == 201, reply.text
    results = await asyncio.gather(register(operator), register(operator))
    ids = {result.raise_for_status().json()["thread_id"] for result in results}
    assert len(ids) == 1
    thread_id = ids.pop()
    if original:
        assert thread_id == original["thread_id"]
    row = await read(operator)
    assert row["support_thread_id"] == thread_id and not row["can_register_question"]
    assert row["support_state"] == "open"
    assert (await sync_client.post(threads, headers=sync_auth_headers, json=body)).json()["thread_id"] == thread_id
    question = await SyncThread.get(thread_id)
    assert question and question.registered_at and question.waiting_since
    assert question.waiting_since >= root.sent_at
    item = await di.support_registration.register(question)
    assert item.links == [
        SyncMessageLink(channel_id=channel, message_id=root.message_id, requester_user_id=root.sender_user_id)
    ]
    assert "before-registration" not in item.model_dump_json()
    deleted = await sync_client.delete(f"{api}/messages/{root.message_id}", headers=sync_auth_headers)
    assert deleted.status_code == 200
    for headers in (operator, sync_auth_headers):
        anchor = await read(headers)
        assert anchor["thread_anchor"] and anchor["contents"] == [] and anchor["reactions"] == []
        assert anchor["support_thread_id"] == thread_id and "before-registration" not in str(anchor)
    previews = await sync_client.post(
        "/sync/api/v1/support/previews", headers=operator, json={"message_ids": [root.message_id]},
    )
    assert previews.raise_for_status().json()["previews"] == {}
    await worktracker_di.work_item_service.claim(
        company_id="system", work_item_id=item.work_item_id, user_id=queue.owner_user_id,
    )
    answer = await sync_client.post(
        f"{api}/messages", headers=operator, json={"thread_id": thread_id, "contents": [{**content, "data": {"body": "answer"}}]},
    )
    assert answer.status_code == 201, answer.text
    reply_id = answer.json()["message_id"]
    notices = await platform_events_listener(
        "notify/sync/sync_new_message_received", sync_user_id, 15.0,
        match=lambda payload: payload.get("data", {}).get("message_id") == reply_id,
    )
    assert notices, "New replies must reach the customer even when the opening message has been deleted"
    notice = notices[0]["payload"]
    assert notice["action_url"] == f"/sync/c/{channel}?message={reply_id}"
    assert "before-registration" not in str(notice) and "answer" not in notice["message"]
    history = await sync_client.get(f"{api}/threads/{thread_id}/messages", headers=sync_auth_headers)
    texts = [m["contents"][0]["data"]["body"] for m in history.raise_for_status().json()["items"]]
    assert texts == (["details", "answer"] if with_thread else ["answer"])


async def test_opening_same_root_concurrently_reuses_thread_and_pages_with_exact_total(
    sync_client, sync_auth_headers, sync_database: None, company_id, unique_id,
):
    channel = await create_topic_channel_via_http(
        sync_client, sync_auth_headers, company_id=company_id, unique_id=unique_id,
        suffix="roots", channel_name="Parallel",
    )
    path = "/sync/api/v1/threads/"

    async def open_thread(root_id: str):
        result = await sync_client.post(path, headers=sync_auth_headers, json={"root_message_id": root_id})
        return result.raise_for_status().json()["thread_id"]

    ids: set[str] = set()
    for title in ("First", "Second"):
        root = await sync_client.post(
            f"/sync/api/v1/channels/{channel}/messages", headers=sync_auth_headers,
            json={"contents": [{"type": "text/plain", "order": 0, "data": {"body": title}}]},
        )
        message_id = root.raise_for_status().json()["message_id"]
        concurrent = await asyncio.gather(*(open_thread(message_id) for _ in range(3)))
        assert len(set(concurrent)) == 1
        ids.add(concurrent[0])
        denied = await sync_client.post(
            path, headers=sync_auth_headers, json={"root_message_id": message_id, "register_question": True},
        )
        assert denied.status_code == 403
    assert len(ids) == 2
    for offset in range(3):
        page = (await sync_client.get(
            path, headers=sync_auth_headers, params={"channel_id": channel, "limit": 1, "offset": offset},
        )).raise_for_status().json()
        assert page["total"] == 2
        if offset == 2:
            assert page["items"] == []
        else:
            assert len(page["items"]) == 1
            ids.remove(page["items"][0]["thread_id"])
    assert not ids
