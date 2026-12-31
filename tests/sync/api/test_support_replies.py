"""Смена исполнителя, конкурентное закрытие и подтверждение доставки между сервисами."""

import asyncio
from uuid import uuid4

import pytest

from apps.sync.models.message import SyncMessage
from apps.sync.models.messages import MessageContentModel
from apps.sync.models.threads import SyncThread
from core.authz.company_sync import remove_company_member
from core.models.identity_models import Company, User
from core.utils.time import utcnow
from core.utils.tokens import get_token_service
from core.worktracker.models import (
    QueueAssignment,
    SyncMessageLink,
    UserActor,
    WorkItem,
    WorkItemState,
)
from core.worktracker.models.response import ReplyDecision, ReplyIntent
from tests.fixtures.auth import set_test_company_member_roles
from tests.fixtures.platform_events import platform_events_listener as observe_notifications
from tests.sync.conftest import require_sync_di

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(120)]


def text_block(text):
    return {"type": "text/plain", "data": {"body": text}, "order": 0}


async def test_question_operator_transfer_and_decision(
    sync_client, sync_auth_headers, system_user2_id, auth_headers_system_user2, worktracker_di,
    worktracker_client, platform_events_listener,
):
    service = worktracker_di.work_item_service
    queue = await service.ensure_support_queue()
    owner = queue.owner_user_id
    actor = UserActor(user_id=system_user2_id)
    assert actor.user_id != owner
    operator = {"Authorization": f"Bearer {get_token_service().create_token(owner, company_id='system')}"}
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers,
    )).raise_for_status().json()["channel_id"]
    path = f"/sync/api/v1/channels/{channel}/messages"

    async def send(headers, body):
        return await sync_client.post(path, headers=headers, json=body)

    root_body = {"local_id": uuid4().hex, "contents": [text_block("Нужна помощь")]}
    root = (await send(sync_auth_headers, root_body)).raise_for_status().json()
    tid = root["support_thread_id"]
    assert (await send(sync_auth_headers, {**root_body, "contents": [text_block("Другой вопрос")]})).status_code == 409

    async def desk(headers):
        return await sync_client.post("/sync/api/v1/support/desk", headers=headers, json={"thread_id": tid})

    assert (await desk(sync_auth_headers)).status_code == 403
    assert (await desk(auth_headers_system_user2)).raise_for_status().json()["work_item_id"] is None
    work_id = (await desk(operator)).raise_for_status().json()["work_item_id"]
    args = {"company_id": "system", "work_item_id": work_id}
    reply = {"thread_id": tid, "contents": [text_block("Уточните")], "local_id": uuid4().hex}
    assert (await send(operator, reply)).status_code == 409
    await service.claim(**args, user_id=owner)
    await service.add_queue_member(company_id="system", work_queue_id=queue.work_queue_id, member=actor, actor_user_id=owner)
    try:
        await service.reassign(
            **args, actor_user_id=owner,
            assignment=QueueAssignment(work_queue_id=queue.work_queue_id, claimed_by_user_id=actor.user_id),
        )
        assert (await desk(operator)).raise_for_status().json()["claimed_by_user_id"] == actor.user_id
        api = f"/worktracker/api/v1/work-items/{work_id}"
        conflict = await worktracker_client.post(f"{api}/claim", headers=operator)
        assert conflict.status_code == 409 and actor.user_id in conflict.text
        assert work_id in conflict.text and "updated_at" in conflict.text and "refresh" in conflict.text
        note = {"text": "Внутренняя запись " + uuid4().hex}
        assert (await worktracker_client.post(f"{api}/comments", headers=operator, json=note)).status_code == 201
        events = await platform_events_listener(
            "notify/sync/sync_new_message_received", None, 10.0,
            match=lambda p: p.get("message") == "Новая внутренняя заметка"
            and p.get("data", {}).get("message_id") == root["message_id"],
        )
        assert len(events) == 1 and events[0]["delivery"]["user_ids"] == [actor.user_id]
        assert events[0]["company_id"] == "system" and note["text"] not in str(events)
        assert (await send(operator, reply)).status_code == 409
        wait = {**reply, "reply_decision": {"after_message_id": root["message_id"], "action": "wait"}}
        assert (await send(sync_auth_headers, wait)).status_code == 403
        first = (await send(auth_headers_system_user2, wait)).raise_for_status().json()
        assert (await send(auth_headers_system_user2, reply)).status_code == 409

        async def activity():
            history = (await sync_client.get(path, headers=sync_auth_headers)).raise_for_status().json()
            return next(m["thread_activity"] for m in history["items"] if m["message_id"] == root["message_id"])

        async def mark(at, thread_id):
            receipt = await sync_client.post(
                f"/sync/api/v1/channels/{channel}/read", headers=sync_auth_headers,
                json={"thread_id": thread_id, "through_message_id": at},
            )
            return receipt.status_code

        async def previews(headers):
            response = await sync_client.post(
                "/sync/api/v1/support/previews", headers=headers, json={"message_ids": [root["message_id"], "unknown"]},
            )
            return response.raise_for_status().json()["activity"]

        assert await previews(sync_auth_headers) == {root["message_id"]: await activity()}
        own = (await previews(auth_headers_system_user2))[root["message_id"]]
        assert own == {
            "thread_id": tid, "reply_count": 1, "sent_at": first["sent_at"],
            "unread_count": 0, "mention_count": 0, "unread_message_id": None,
        }
        assert await activity() == {**own, "unread_count": 1, "unread_message_id": first["message_id"]}
        assert await mark(first["message_id"], None) == 404
        assert await mark(root["message_id"], tid) == 404
        assert await mark(first["message_id"], "other") == 404
        assert await mark(root["message_id"], None) == 204
        assert (await activity())["unread_count"] == 1
        assert await mark(first["message_id"], tid) == 204
        assert (await activity())["unread_count"] == 0
        assert (await previews(sync_auth_headers))[root["message_id"]] == own
        item = await WorkItem.require_in_company("system", work_id)
        assert item.response is not None
        assert item.state == WorkItemState.BLOCKED and item.response.waiting_for_customer
        follow_up = {**reply, "local_id": uuid4().hex, "contents": [text_block("Раздел профиля")]}
        more = (await send(sync_auth_headers, follow_up)).raise_for_status().json()
        current = await WorkItem.require_in_company("system", work_id)
        assert current.response is not None
        assert current.state == WorkItemState.IN_PROGRESS and current.response.waiting_since
        assert not current.response.waiting_for_customer
        assert (await previews(auth_headers_system_user2))[root["message_id"]]["unread_message_id"] == more["message_id"]
        assert await activity() == {**own, "reply_count": 2, "sent_at": more["sent_at"]}
        await service.check_response_alarm("system", work_id, utcnow(), require_sync_di().support_registration.deliver)
        signals = await platform_events_listener(
            "notify/sync/sync_new_message_received", None, 10.0,
            match=lambda p: p.get("data", {}).get("message_id") == more["message_id"],
        )
        assert len(signals) == 1 and signals[0]["delivery"]["user_ids"] == [actor.user_id]
        assert signals[0]["payload"]["action_url"] == f"/sync/c/{channel}?message={more['message_id']}"
        with pytest.raises(ValueError, match="latest reply"):
            await service.complete(**args, actor_user_id=actor.user_id, expected_activity_at=item.response.activity_at)
        address = f"{path}/{more['message_id']}/address"
        found = (await sync_client.get(address, headers=auth_headers_system_user2)).raise_for_status().json()
        assert found == {
            "channel_id": channel, "thread_id": tid, "message_id": more["message_id"], "root_message_id": root["message_id"],
        }
        decision = {"action": "resolve", "after_message_id": first["message_id"]}
        answer = {**reply, "local_id": uuid4().hex, "contents": [text_block("Готово")], "reply_decision": decision}
        assert (await send(auth_headers_system_user2, answer)).status_code == 409
        decision["after_message_id"] = more["message_id"]
        results = await asyncio.gather(*(send(auth_headers_system_user2, answer) for _ in range(3)))
        assert len({result.raise_for_status().json()["message_id"] for result in results}) == 1
        last_id = results[0].json()["message_id"]
        assert (await activity())["unread_count"] == 1
        assert await mark(first["message_id"], tid) == 204
        assert (await activity())["unread_count"] == 1
        assert await mark(last_id, tid) == 204
        assert await mark(first["message_id"], tid) == 204
        assert (await activity())["unread_count"] == 0
        assert await SyncMessage.objects.filter(thread_id=tid).count() == 3
        assert (await WorkItem.require_in_company("system", work_id)).state == WorkItemState.DONE
        assert (await send(sync_auth_headers, {**follow_up, "local_id": uuid4().hex})).status_code == 409
        for parent in (root["message_id"], None):
            fresh = {**root_body, "local_id": uuid4().hex, "parent_message_id": parent}
            submitted = (await send(sync_auth_headers, fresh)).raise_for_status().json()
            next_thread = await SyncThread.get(submitted["support_thread_id"])
            assert next_thread is not None
            linked = await require_sync_di().support_registration.register(next_thread)
            assert linked.work_item_id != work_id
            assert isinstance(linked.links[0], SyncMessageLink)
            assert linked.links[0].continues_message_id == parent
        assert (await send(operator, {**root_body, "local_id": uuid4().hex})).status_code == 403
    finally:
        await service.remove_queue_member(
            company_id=queue.company_id, work_queue_id=queue.work_queue_id, member=actor, actor_user_id=owner,
        )


@pytest.mark.parametrize("delivered", [False, True])
async def test_recover_operator_decision_after_interrupted_send(
    sync_client, sync_auth_headers, worktracker_di, delivered,
):
    service = worktracker_di.work_item_service
    registration = require_sync_di().support_registration
    queue = await service.ensure_support_queue()
    owner = queue.owner_user_id
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers,
    )).raise_for_status().json()["channel_id"]
    path = f"/sync/api/v1/channels/{channel}/messages"
    root = (await sync_client.post(
        path, headers=sync_auth_headers, json={"local_id": uuid4().hex, "contents": [text_block("Помогите")]},
    )).raise_for_status().json()
    question = await SyncThread.get(root["support_thread_id"])
    assert question is not None
    item = await registration.register(question)
    args = {"company_id": "system", "work_item_id": item.work_item_id}
    claim = await service.claim(**args, user_id=owner)
    source = SyncMessageLink(channel_id=channel, message_id=root["message_id"])
    intent = ReplyIntent(
        message_id=uuid4().hex, sender_id=owner, team=True,
        decision=ReplyDecision(action="resolve", after_message_id=root["message_id"]),
    )
    await service.reserve_reply("system", source, intent)
    with pytest.raises(ValueError, match="pending"):
        await service.reassign(**args, actor_user_id=owner, assignment=QueueAssignment(work_queue_id=queue.work_queue_id))
    with pytest.raises(ValueError, match="pending"):
        await service.complete(**args, actor_user_id=owner, expected_activity_at=claim.response.activity_at)
    if delivered:
        await SyncMessage.create_with_contents(
            message_id=intent.message_id, company_id=question.company_id, channel_id=channel, sender_user_id=owner,
            thread_id=question.thread_id, parent_message_id=None, status="sent", sent_at=utcnow(),
            contents=[MessageContentModel.model_validate(text_block("Готово"))],
            team_response=True, reply_decision=intent.decision,
        )
    await registration.reconcile()
    final = await WorkItem.require_in_company("system", item.work_item_id)
    assert final.reply_intent is None
    assert final.state == (WorkItemState.DONE if delivered else WorkItemState.IN_PROGRESS)
    await registration.reconcile()
    assert (await WorkItem.require_in_company("system", item.work_item_id)).updated_at == final.updated_at
    assert await SyncMessage.objects.filter(thread_id=question.thread_id).count() == int(delivered)


async def test_new_customer_reply_and_completion_are_serialized(sync_client, sync_auth_headers, worktracker_di):
    service = worktracker_di.work_item_service
    queue = await service.ensure_support_queue()
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers,
    )).raise_for_status().json()["channel_id"]
    path = f"/sync/api/v1/channels/{channel}/messages"
    root = (await sync_client.post(
        path, headers=sync_auth_headers, json={"local_id": uuid4().hex, "contents": [text_block("Подключение")]},
    )).raise_for_status().json()
    question = await SyncThread.get(root["support_thread_id"])
    assert question is not None
    item = await require_sync_di().support_registration.register(question)
    args = {"company_id": "system", "work_item_id": item.work_item_id}
    claimed = await service.claim(**args, user_id=queue.owner_user_id)
    body = {"local_id": uuid4().hex, "thread_id": question.thread_id, "contents": [text_block("Ещё детали")]}

    async def close():
        try:
            return (await service.complete(
                **args, actor_user_id=queue.owner_user_id, expected_activity_at=claimed.response.activity_at,
            )).newly_terminal
        except ValueError as exc:
            assert "pending" in str(exc) or "latest reply" in str(exc)
            return False

    result, closed = await asyncio.gather(sync_client.post(path, headers=sync_auth_headers, json=body), close())
    final = await WorkItem.require_in_company("system", item.work_item_id)
    assert final.reply_intent is None
    assert final.response is not None
    if closed:
        assert result.status_code == 409
        assert final.state == WorkItemState.DONE
        assert await SyncMessage.objects.filter(thread_id=question.thread_id).count() == 0
    else:
        assert result.status_code == 201
        assert final.response.activity_at > claimed.response.activity_at
        assert final.state == WorkItemState.IN_PROGRESS and final.response.waiting_since
        assert await SyncMessage.objects.filter(thread_id=question.thread_id).count() == 1


async def test_active_company_controls_dual_member_and_combined_notification(
    sync_client, sync_auth_headers, sync_auth_headers_user2, sync_user_id, sync_user2_id, worktracker_di,
    platform_events_listener,
):
    service = worktracker_di.work_item_service
    queue = await service.ensure_support_queue()
    owner = queue.owner_user_id
    actor = await User.get(sync_user2_id)
    assert actor is not None
    authz = require_sync_di().authz_service
    original = actor.model_copy(deep=True)
    assert "system" not in actor.companies
    actor.companies["system"] = ["member"]
    await User.set(actor)
    await set_test_company_member_roles(authz, company_id="system", user_id=sync_user2_id, roles=["member"])

    def system_headers(uid):
        return {"Authorization": f"Bearer {get_token_service().create_token(uid, company_id='system')}"}

    try:
        channel = (await sync_client.post(
            "/sync/api/v1/support/resolve", headers=sync_auth_headers,
        )).raise_for_status().json()["channel_id"]
        path = f"/sync/api/v1/channels/{channel}/messages"
        root_body = {"local_id": uuid4().hex, "contents": [text_block("Клиент")]}
        system = system_headers(sync_user2_id)
        assert (await sync_client.post(path, headers=system, json=root_body)).status_code == 403
        root = (await sync_client.post(path, headers=sync_auth_headers, json=root_body)).raise_for_status().json()
        tid = root["support_thread_id"]
        question = await SyncThread.get(tid)
        assert question is not None
        item = await require_sync_di().support_registration.register(question)
        reply = {"thread_id": tid, "contents": [text_block("Коллега")], "local_id": uuid4().hex}
        assert (await sync_client.post(path, headers=system, json=reply)).status_code == 409
        sent = (await sync_client.post(path, headers=sync_auth_headers_user2, json=reply)).raise_for_status().json()
        assert sent["support_team_reply"] is False
        args = {"company_id": "system", "work_item_id": item.work_item_id}
        claimed = await service.claim(**args, user_id=owner)
        assert claimed.response.waiting_since and claimed.response.first_answered_at is None
        decision = {
            "thread_id": tid, "contents": [text_block("Ответ")], "local_id": uuid4().hex,
            "reply_decision": {"after_message_id": sent["message_id"], "action": "resolve"},
        }
        assert (await sync_client.post(path, headers=sync_auth_headers_user2, json=decision)).status_code == 403
        result = (await sync_client.post(path, headers=system_headers(owner), json=decision)).raise_for_status().json()
        final = await WorkItem.require_in_company("system", item.work_item_id)
        assert result["support_team_reply"] is True
        assert final.response is not None
        assert final.state == WorkItemState.DONE and final.response.resolved_by_reply
        event = "notify/sync/sync_new_message_received"
        notices = await platform_events_listener(
            event, None, 15.0,
            match=lambda p: p.get("data", {}).get("message_id") in {sent["message_id"], result["message_id"]},
        )
        notices += await platform_events_listener(event, None, 1.0)
        relevant = [
            entry for entry in notices
            if entry["payload"].get("data", {}).get("message_id") in {sent["message_id"], result["message_id"]}
        ]
        assert sorted(uid for entry in relevant for uid in entry["delivery"]["user_ids"]) == sorted([sync_user_id, sync_user2_id])
        for entry in relevant:
            assert entry["company_id"] == question.company_id
            assert entry["payload"]["priority"] == "high"
            assert entry["payload"]["action_url"] == f"/sync/c/{channel}?message={result['message_id']}"
            assert entry["payload"]["message"] == "Вам ответили и закрыли вопрос"
    finally:
        await User.set(original)
        _ = await Company.discard_member("system", sync_user2_id)
        await remove_company_member(authz, company_id="system", user_id=sync_user2_id)


async def test_system_requester_cannot_operate_own_question_or_read_private_notes(
    sync_client, worktracker_client, worktracker_di, auth_headers_system_user2, system_user2_id,
):
    service = worktracker_di.work_item_service
    queue = await service.ensure_support_queue()
    owner = queue.owner_user_id
    actor = UserActor(user_id=system_user2_id)
    assert actor.user_id != owner
    operator = {"Authorization": f"Bearer {get_token_service().create_token(owner, company_id='system')}"}
    await service.add_queue_member(company_id="system", work_queue_id=queue.work_queue_id, member=actor, actor_user_id=owner)
    try:
        private = await sync_client.post(
            "/sync/api/v1/support/resolve", headers=auth_headers_system_user2, json={"private": True},
        )
        channel = private.raise_for_status().json()["channel_id"]
        messages = f"/sync/api/v1/channels/{channel}/messages"
        first = await sync_client.post(
            messages, headers=auth_headers_system_user2,
            json={"local_id": uuid4().hex, "contents": [text_block("Нужна помощь коллеги")]},
        )
        thread = await SyncThread.get(first.raise_for_status().json()["support_thread_id"])
        assert thread and thread.created_by_user_id == actor.user_id
        work = await require_sync_di().support_registration.register(thread)
        api = f"/worktracker/api/v1/work-items/{work.work_item_id}"
        assert not await service.operator_authorized(work, actor.user_id)
        assert (await worktracker_client.post(f"{api}/claim", headers=auth_headers_system_user2)).status_code == 403
        assert (await worktracker_client.post(f"{api}/claim", headers=operator)).status_code == 200
        with pytest.raises(ValueError, match="requester"):
            await service.reassign(
                company_id="system", work_item_id=work.work_item_id, actor_user_id=owner,
                assignment=QueueAssignment(work_queue_id=queue.work_queue_id, claimed_by_user_id=actor.user_id),
            )
        comments = f"{api}/comments"
        note = {"text": "internal " + uuid4().hex}
        assert (await worktracker_client.post(comments, headers=operator, json=note)).status_code == 201
        assert (await worktracker_client.post(comments, headers=auth_headers_system_user2, json=note)).status_code == 404
        assert (await worktracker_client.get(comments, headers=auth_headers_system_user2)).status_code == 404
        rows = (await worktracker_client.get(comments, headers=operator)).raise_for_status().json()["items"]
        assert [row["text"] for row in rows] == [note["text"]]
        history = await sync_client.get(messages, headers=auth_headers_system_user2)
        assert note["text"] not in history.raise_for_status().text
        assert note["text"] not in (await WorkItem.require_in_company("system", work.work_item_id)).model_dump_json()
    finally:
        await service.remove_queue_member(
            company_id=queue.company_id, work_queue_id=queue.work_queue_id, member=actor, actor_user_id=owner,
        )


async def test_named_operator_receives_one_mention_in_system_instead_of_duty_duplicate(
    sync_client, sync_auth_headers, worktracker_di, platform_events_listener,
):
    service = worktracker_di.work_item_service
    owner = (await service.ensure_support_queue()).owner_user_id
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers,
    )).raise_for_status().json()["channel_id"]
    message = (await sync_client.post(
        f"/sync/api/v1/channels/{channel}/messages", headers=sync_auth_headers,
        json={"contents": [text_block("Нужна помощь")], "mentioned_user_ids": [owner], "local_id": uuid4().hex},
    )).raise_for_status().json()
    question = await SyncThread.get(message["support_thread_id"])
    assert question is not None
    registration = require_sync_di().support_registration
    item = await registration.register(question)
    target, excluded = await SyncMessage.response_trigger(question)
    assert target == message["message_id"] and owner in excluded
    notices = await platform_events_listener(
        "notify/sync/mention_received", owner, 10.0, match=lambda p: p.get("data", {}).get("message_id") == target,
    )
    assert len(notices) == 1 and notices[0]["company_id"] == "system"
    assert notices[0]["payload"]["priority"] == "high"
    await service.check_response_alarm("system", item.work_item_id, utcnow(), registration.deliver)
    duplicates = await platform_events_listener("notify/sync/sync_new_message_received", owner, 1.0)
    assert not [e for e in duplicates if e["payload"].get("data", {}).get("message_id") == target]


async def test_mute_hides_mention_and_team_reply_but_preserves_unread(
    sync_client, sync_auth_headers, sync_user_id, platform_events_listener, worktracker_di,
):
    service = worktracker_di.work_item_service
    owner = (await service.ensure_support_queue()).owner_user_id
    system = {"Authorization": f"Bearer {get_token_service().create_token(owner, company_id='system')}"}
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers, json={"private": True},
    )).raise_for_status().json()["channel_id"]
    path = f"/sync/api/v1/channels/{channel}"
    root = (await sync_client.post(
        f"{path}/messages", headers=sync_auth_headers, json={"contents": [text_block("Вопрос")], "local_id": uuid4().hex},
    )).raise_for_status().json()
    tid = root["support_thread_id"]
    question = await SyncThread.get(tid)
    assert question is not None
    item = await require_sync_di().support_registration.register(question)
    await service.claim(company_id="system", work_item_id=item.work_item_id, user_id=owner)

    async def mute(value):
        result = await sync_client.patch(
            f"{path}/notification-settings", headers=sync_auth_headers, json={"notifications_muted": value},
        )
        assert result.status_code == 200

    async def answer(mentions):
        response = await sync_client.post(
            f"{path}/messages", headers=system, json={
                "contents": [text_block("Ответ")], "thread_id": tid, "local_id": uuid4().hex, "mentioned_user_ids": mentions,
            },
        )
        return response.raise_for_status().json()["message_id"]

    await mute(True)
    try:
        async with observe_notifications() as mentions:
            quiet = await answer([sync_user_id])
            silent = await answer([])
            signals = await mentions("notify/sync/mention_received", sync_user_id, 1.0)
        assert not [e for e in signals if e["payload"].get("data", {}).get("message_id") == quiet]
        saved = await SyncMessage.get(silent)
        assert saved is not None and saved.support_team_reply
        history = (await sync_client.get(f"{path}/messages", headers=sync_auth_headers)).raise_for_status().json()
        row = next(m for m in history["items"] if m["message_id"] == root["message_id"])
        activity = row["thread_activity"]
        assert activity["reply_count"] == activity["unread_count"] == 2
        assert activity["mention_count"] == 1 and activity["unread_message_id"] == quiet
        receipt = await sync_client.post(
            f"{path}/read", headers=sync_auth_headers, json={"thread_id": tid, "through_message_id": quiet},
        )
        assert receipt.status_code == 204
        previews = await sync_client.post(
            "/sync/api/v1/support/previews", headers=sync_auth_headers, json={"message_ids": [root["message_id"]]},
        )
        assert previews.raise_for_status().json()["activity"][root["message_id"]] == {
            **activity, "unread_count": 1, "mention_count": 0, "unread_message_id": silent,
        }
    finally:
        await mute(False)
    audible = await answer([])
    signals = await platform_events_listener(
        "notify/sync/sync_new_message_received", sync_user_id, 10.0,
        match=lambda p: p.get("data", {}).get("message_id") in {quiet, silent, audible},
    )
    assert [entry["payload"]["data"]["message_id"] for entry in signals] == [audible]


async def test_thread_activity_prioritizes_mentions_and_tracks_edits_and_deletes(
    sync_client, sync_auth_headers, auth_headers_system_user2, system_user2_id, worktracker_di,
):
    queue = await worktracker_di.work_item_service.ensure_support_queue()
    owner = queue.owner_user_id
    operator = {"Authorization": f"Bearer {get_token_service().create_token(owner, company_id='system')}"}
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers, json={"private": True},
    )).raise_for_status().json()["channel_id"]
    path = f"/sync/api/v1/channels/{channel}/messages"

    async def send(body, thread=None):
        response = await sync_client.post(path, headers=sync_auth_headers, json={
            "contents": [text_block(body)], "thread_id": thread, "local_id": uuid4().hex,
        })
        return response.raise_for_status().json()

    root = await send("Question")
    key = root["message_id"]
    thread = root["support_thread_id"]

    async def preview(headers):
        response = await sync_client.post(
            "/sync/api/v1/support/previews", headers=headers, json={"message_ids": [key]},
        )
        return response.raise_for_status().json()["activity"].get(key)

    assert await preview(operator) is None
    first = await send("First", thread)
    last = await send("Second", thread)
    assert await preview(sync_auth_headers) == {
        "thread_id": thread, "sent_at": last["sent_at"], "reply_count": 2,
        "unread_count": 0, "mention_count": 0, "unread_message_id": None,
    }
    initial = await preview(operator)
    assert initial["unread_count"] == 2 and initial["unread_message_id"] == first["message_id"]
    assert system_user2_id != owner and await preview(auth_headers_system_user2) is None
    url = f"{path}/{last['message_id']}"
    block = text_block(f"@{owner} @{owner}")
    block["data"]["mentions"] = [owner, owner]
    edited = (await sync_client.patch(url, headers=sync_auth_headers, json={"contents": [block]})).raise_for_status().json()
    assert edited["mentioned_user_ids"] == [owner]
    assert await preview(operator) == {**initial, "mention_count": 1, "unread_message_id": last["message_id"]}
    assert (await preview(sync_auth_headers))["mention_count"] == 0
    cleared = await sync_client.patch(url, headers=sync_auth_headers, json={"contents": [text_block("Revised")]})
    assert cleared.status_code == 200 and await preview(operator) == initial
    assert (await sync_client.delete(url, headers=sync_auth_headers)).status_code == 200
    assert await preview(operator) == {**initial, "sent_at": first["sent_at"], "unread_count": 1, "reply_count": 1}
    assert (await sync_client.delete(f"{path}/{first['message_id']}", headers=sync_auth_headers)).status_code == 200
    assert await preview(operator) is None and await preview(sync_auth_headers) is None


async def test_removing_operator_invalidates_only_their_sessions_and_blocks_existing_private_link(
    sync_client, sync_auth_headers, auth_headers_system_user2, system_user2_id, worktracker_di, platform_events_listener,
):
    service = worktracker_di.work_item_service
    queue = await service.ensure_support_queue()
    membership = {
        "work_queue_id": queue.work_queue_id, "member": UserActor(user_id=system_user2_id),
        "actor_user_id": queue.owner_user_id,
    }
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers, json={"private": True},
    )).raise_for_status().json()["channel_id"]
    path = f"/sync/api/v1/channels/{channel}/messages"
    root = (await sync_client.post(
        path, headers=sync_auth_headers, json={"contents": [text_block("Только автор и команда")], "local_id": uuid4().hex},
    )).raise_for_status().json()
    preview = {"message_ids": [root["message_id"]]}
    await service.add_queue_member(company_id="system", **membership)
    try:
        assert (await sync_client.get(path, headers=auth_headers_system_user2)).status_code == 200
        known = await sync_client.post("/sync/api/v1/support/previews", headers=auth_headers_system_user2, json=preview)
        assert root["message_id"] in known.raise_for_status().json()["previews"]
    finally:
        await service.remove_queue_member(company_id=queue.company_id, **membership)
    changes = await platform_events_listener(
        "worktracker/work_queue/access_changed", None, 5.0,
        match=lambda p: p.get("work_queue_id") == queue.work_queue_id and p.get("user_id") == system_user2_id,
    )
    assert [row["payload"]["removed"] for row in changes] == [False, True]
    for event in changes:
        assert event["delivery"]["user_ids"] == [system_user2_id]
        assert event["payload"]["work_queue_slug"] == queue.work_queue_slug
        assert channel not in str(event["payload"])
    assert (await sync_client.get(path, headers=auth_headers_system_user2)).status_code in (403, 404)
    hidden = await sync_client.post("/sync/api/v1/support/previews", headers=auth_headers_system_user2, json=preview)
    assert hidden.raise_for_status().json() == {"previews": {}, "activity": {}}
    assert (await sync_client.get(path, headers=sync_auth_headers)).status_code == 200


async def test_only_the_question_author_can_confirm_a_reviewed_solution(
    sync_client, sync_auth_headers, sync_auth_headers_user2, worktracker_di, sync_user_id,
):
    service = worktracker_di.work_item_service
    registration = require_sync_di().support_registration
    channel = (await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers,
    )).raise_for_status().json()["channel_id"]
    path = f"/sync/api/v1/channels/{channel}/messages"
    root = (await sync_client.post(
        path, headers=sync_auth_headers, json={"contents":[text_block("Помогите")], "local_id":uuid4().hex},
    )).raise_for_status().json()
    thread = await SyncThread.get(root["support_thread_id"])
    assert thread is not None
    item = await registration.register(thread)
    source = registration.source(thread)

    async def confirm(headers, message_id):
        return await sync_client.post(
            "/sync/api/v1/support/confirm", headers=headers,
            json={"thread_id":thread.thread_id, "after_message_id":message_id},
        )

    assert (await confirm(sync_auth_headers_user2, root["message_id"])).status_code == 404
    intent = ReplyIntent(message_id=uuid4().hex, sender_id=sync_user_id, team=False)
    await service.reserve_reply("system", source, intent)
    try:
        assert (await confirm(sync_auth_headers, root["message_id"])).status_code == 409
    finally:
        await service.discard_reply("system", item.work_item_id, intent)
    update = (await sync_client.post(
        path, headers=sync_auth_headers_user2,
        json={"contents":[text_block("Нашли решение")], "thread_id":thread.thread_id, "local_id":uuid4().hex},
    )).raise_for_status().json()
    assert (await confirm(sync_auth_headers, root["message_id"])).status_code == 409
    assert (await confirm(sync_auth_headers_user2, update["message_id"])).status_code == 404
    with pytest.raises(ValueError, match="source confirmation"):
        await service.complete(
            company_id="system", work_item_id=item.work_item_id, actor_user_id=sync_user_id,
            confirmation=source.model_copy(update={"message_id":"wrong"}),
        )
    saved = (await confirm(sync_auth_headers, update["message_id"])).raise_for_status().json()
    assert saved["support_state"] == "done" and saved["support_thread_id"] == thread.thread_id
    assert "work_item_id" not in saved and "claimed_by_user_id" not in saved
    assert (await confirm(sync_auth_headers, update["message_id"])).raise_for_status().json() == saved
    current = await WorkItem.require_in_company("system", item.work_item_id)
    assert current.response is not None and current.response.confirmed_by_requester
    assert not current.response_alert_at and not current.reply_intent
