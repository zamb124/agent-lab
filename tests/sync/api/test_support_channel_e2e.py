"""E2E канала поддержки: ленивый resolve, каскады FGA, изоляция, internal init (sync.mdc)."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
import pytest_asyncio

from apps.sync.models.channel import SyncChannel
from apps.sync.models.channel_company_grant import SyncChannelCompanyGrant
from apps.sync.models.channel_invite import SyncChannelInvite
from apps.sync.models.threads import SyncThread
from core.authz.company_sync import remove_company_member
from core.authz.models import AuthzObject, AuthzSubject
from core.authz.types import AuthzRelation, AuthzSubjectKind
from core.models.identity_models import Company, User
from core.utils.tokens import get_token_service
from core.worktracker.models import SyncMessageLink
from tests.fixtures.auth import set_test_company_member_roles
from tests.sync.conftest import require_sync_di

pytestmark = [pytest.mark.timeout(120)]


@pytest_asyncio.fixture()
async def outsider_headers(
    sync_database: None,
    unique_id: str,
) -> tuple[str, str, dict[str, str]]:
    """Посторонняя компания без отношения к поддержке: (company_id, user_id, headers)."""
    di = require_sync_di()
    company_x_id = f"test_company_x_{unique_id}"
    user_x_id = f"sync_outsider_{unique_id}"
    await Company.set(
        Company(
            company_id=company_x_id,
            name=f"Outsider {company_x_id}",
            owner_user_id=user_x_id,
            members={user_x_id: ["owner", "admin"]},
            balance=1000.0,
        )
    )
    await set_test_company_member_roles(
        di.authz_service, company_id=company_x_id, user_id=user_x_id, roles=["owner", "admin"]
    )
    await User.set(
        User(
            user_id=user_x_id,
            name="Outsider",
            emails=[f"{user_x_id}@test.local"],
            companies={company_x_id: ["owner", "admin"]},
            active_company_id=company_x_id,
        )
    )
    token = get_token_service().create_token(user_x_id, company_id=company_x_id)
    return company_x_id, user_x_id, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_support_resolve_creates_idempotently_with_cascades(
    sync_client,
    sync_auth_headers: dict[str, str],
    sync_database: None,
    company_id: str,
) -> None:
    r1 = await sync_client.post("/sync/api/v1/support/resolve", headers=sync_auth_headers)
    assert r1.status_code == 200, r1.text
    body1 = r1.json()
    assert body1["type"] == "support"
    channel_id = body1["channel_id"]
    company = await Company.get(company_id)
    assert company is not None
    assert body1["company_id"] == company_id
    assert body1["owner_company_name"] == company.name
    assert body1["owner_company_subdomain"] == company.subdomain

    r2 = await sync_client.post("/sync/api/v1/support/resolve", headers=sync_auth_headers)
    assert r2.status_code == 200, r2.text
    assert r2.json()["channel_id"] == channel_id, "resolve обязан быть идемпотентным"

    rows = await SyncChannel.objects.filter(company_id=company_id, channel_type="support").all()
    assert len(rows) == 1, "ровно один support-канал на компанию"

    # каскадные гранты: зеркало + FGA tuples (клиент и system)
    mirror = await SyncChannelCompanyGrant.list_company_ids_for_channel_asc(channel_id)
    assert company_id in mirror
    assert "system" in mirror, "каскад system обязателен для не-system компании"

    di = require_sync_di()
    tuples = await di.authz_service.list_tuples(AuthzObject.sync_channel(channel_id))
    assert all(t.subject.kind != AuthzSubjectKind.USER for t in tuples)
    member_subjects = {
        (t.subject.kind, t.subject.value)
        for t in tuples
        if t.relation == AuthzRelation.MEMBER
    }
    assert (
        AuthzSubjectKind.COMPANY_MEMBER,
        company_id,
    ) in member_subjects, "FGA каскад company#member клиента отсутствует"
    assert (
        AuthzSubjectKind.COMPANY_MEMBER,
        "system",
    ) in member_subjects, "FGA каскад company#member system отсутствует"


@pytest.mark.asyncio
async def test_support_channel_in_member_inbox(
    sync_client,
    sync_auth_headers: dict[str, str],
    sync_database: None,
    company_id: str,
) -> None:
    r = await sync_client.post("/sync/api/v1/support/resolve", headers=sync_auth_headers)
    assert r.status_code == 200, r.text
    channel_id = r.json()["channel_id"]

    inbox = await sync_client.get("/sync/api/v1/channels/", headers=sync_auth_headers)
    assert inbox.status_code == 200, inbox.text
    ids = [item["channel_id"] for item in inbox.json()["items"]]
    assert channel_id in ids, "support-канал обязан быть в инбоксе участника компании"


@pytest.mark.asyncio
async def test_support_system_member_reads_cross_company(
    sync_client,
    sync_auth_headers: dict[str, str],
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Участник system-команды видит support-канал клиента через каскад — ядро механики."""
    r = await sync_client.post("/sync/api/v1/support/resolve", headers=sync_auth_headers)
    assert r.status_code == 200, r.text
    channel_id = r.json()["channel_id"]

    di = require_sync_di()
    sys_user_id = f"sys_member_{unique_id}"
    await set_test_company_member_roles(
        di.authz_service, company_id="system", user_id=sys_user_id, roles=["member"]
    )
    try:
        can_view = await di.authz_service.check(
            AuthzSubject.user(sys_user_id),
            AuthzRelation.CAN_VIEW,
            AuthzObject.sync_channel(channel_id),
        )
        assert can_view, "system-участник обязан видеть support-канал клиента через каскад"
        question = await sync_client.post(
            f"/sync/api/v1/channels/{channel_id}/messages", headers=sync_auth_headers,
            json={"contents": [{"type": "text/plain", "data": {"body": "Вопрос о доступе"}, "order": 0}]},
        )
        thread_id = question.raise_for_status().json()["support_thread_id"]
        queue = await di.support_registration.ensure_queue()
        desk = await di.support_registration.operator_desk(thread_id, sys_user_id)
        assert desk.contact_user_id == queue.owner_user_id
        assert desk.work_item_id is None and desk.claimed_by_user_id is None and not desk.confirming
        assert not await di.authz_service.can_view(AuthzObject.work_queue(queue.work_queue_id), user_id=sys_user_id)
        owner = await di.support_registration.operator_desk(thread_id, queue.owner_user_id)
        assert owner.work_item_id and owner.contact_user_id is None
    finally:
        # roster-членство без User-строки отравляет ensure_system_user_bindings
        # (User not found) во всех последующих прогонах mail-тестов — убираем за собой.
        _ = await Company.discard_member("system", sys_user_id)
        await remove_company_member(
            di.authz_service, company_id="system", user_id=sys_user_id
        )


@pytest.mark.asyncio
async def test_support_stranger_denied_and_invisible(
    sync_client,
    sync_auth_headers: dict[str, str],
    outsider_headers: tuple[str, str, dict[str, str]],
    sync_database: None,
    company_id: str,
) -> None:
    _cx, _ux, x_headers = outsider_headers
    r = await sync_client.post("/sync/api/v1/support/resolve", headers=sync_auth_headers)
    channel_id = r.json()["channel_id"]

    members = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/members", headers=x_headers
    )
    assert members.status_code in (403, 404), members.text
    messages = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/messages", headers=x_headers
    )
    assert messages.status_code in (403, 404), messages.text

    inbox = await sync_client.get("/sync/api/v1/channels/", headers=x_headers)
    assert inbox.status_code == 200, inbox.text
    ids = [item["channel_id"] for item in inbox.json()["items"]]
    assert channel_id not in ids, "чужой support-канал не должен быть виден постороннему"


@pytest.mark.asyncio
async def test_support_system_company_has_no_system_cascade(
    sync_client,
    sync_database: None,
    unique_id: str,
) -> None:
    """Support system-компании не дублирует каскад на саму себя."""
    di = require_sync_di()
    sys_user_id = f"sys_owner_{unique_id}"
    await set_test_company_member_roles(
        di.authz_service, company_id="system", user_id=sys_user_id, roles=["owner", "admin"]
    )
    await User.set(
        User(
            user_id=sys_user_id,
            name="SysOwner",
            emails=[f"{sys_user_id}@test.local"],
            companies={"system": ["owner", "admin"]},
            active_company_id="system",
        )
    )
    token = get_token_service().create_token(sys_user_id, company_id="system")
    headers = {"Authorization": f"Bearer {token}"}

    r = await sync_client.post("/sync/api/v1/support/resolve", headers=headers)
    assert r.status_code == 200, r.text
    channel_id = r.json()["channel_id"]
    mirror = await SyncChannelCompanyGrant.list_company_ids_for_channel_asc(channel_id)
    assert mirror == ["system"], f"для system только один каскад, получено: {mirror}"


@pytest.mark.asyncio
async def test_internal_company_init_idempotent(
    sync_client,
    sync_database: None,
    unique_id: str,
) -> None:
    """Internal init: topic + support, повторный вызов не дублирует (retry company_init)."""
    di = require_sync_di()
    company_i_id = f"test_company_init_{unique_id}"
    user_i_id = f"sync_init_owner_{unique_id}"
    await Company.set(
        Company(
            company_id=company_i_id,
            name=f"Init {company_i_id}",
            owner_user_id=user_i_id,
            members={user_i_id: ["owner", "admin"]},
            balance=1000.0,
        )
    )
    await set_test_company_member_roles(
        di.authz_service, company_id=company_i_id, user_id=user_i_id, roles=["owner", "admin"]
    )
    await User.set(
        User(
            user_id=user_i_id,
            name="InitOwner",
            emails=[f"{user_i_id}@test.local"],
            companies={company_i_id: ["owner", "admin"]},
            active_company_id=company_i_id,
        )
    )
    from core.internal_context_headers import build_internal_context_headers

    headers = build_internal_context_headers(company_id=company_i_id, user_id=user_i_id)

    r1 = await sync_client.post(
        "/sync/api/v1/internal/company/init",
        headers=headers,
        json={"company_id": company_i_id, "company_name": f"Init {company_i_id}"},
    )
    assert r1.status_code == 200, r1.text
    first = r1.json()
    assert first["topic_channel_id"]
    assert first["support_channel_id"]

    r2 = await sync_client.post(
        "/sync/api/v1/internal/company/init",
        headers=headers,
        json={"company_id": company_i_id, "company_name": f"Init {company_i_id}"},
    )
    assert r2.status_code == 200, r2.text
    assert r2.json() == first, "повторный init обязан вернуть те же каналы"

    topics = await SyncChannel.objects.filter(company_id=company_i_id, channel_type="topic").all()
    assert len(topics) == 1, "internal init не должен дублировать topic-канал"


@pytest.mark.asyncio
async def test_concurrent_support_resolve(sync_client, outsider_headers) -> None:
    company_id, _, headers = outsider_headers
    responses = await asyncio.gather(*(
        sync_client.post("/sync/api/v1/support/resolve", headers=headers) for _ in range(5)
    ))
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    assert len({r.json()["channel_id"] for r in responses}) == 1
    rows = await SyncChannel.objects.filter(company_id=company_id, channel_type="support").all()
    assert len(rows) == 1
    assert await SyncChannelCompanyGrant.list_company_ids_for_channel_asc(
        rows[0].channel_id
    ) == sorted([company_id, "system"])


@pytest.mark.asyncio
async def test_support_managed_channel_rejects_manual_create(sync_client, outsider_headers) -> None:
    company_id, _, headers = outsider_headers
    response = await sync_client.post(
        "/sync/api/v1/channels/", headers=headers,
        json={"type": "support", "name": "Fake", "member_ids": ["unknown"]},
    )
    assert response.status_code == 403, response.text
    assert await SyncChannel.objects.filter(company_id=company_id, channel_type="support").all() == []


@pytest.mark.asyncio
async def test_question_registered_once_and_isolated(sync_client, outsider_headers, sync_auth_headers) -> None:
    company_id, author, headers = outsider_headers
    resolved = await sync_client.post("/sync/api/v1/support/resolve", headers=headers)
    channel = resolved.raise_for_status().json()["channel_id"]
    path = f"/sync/api/v1/channels/{channel}/messages"
    body = {"local_id": str(uuid4()), "contents": [{"type": "text/plain", "data": {"body": "Вопрос"}, "order": 0}]}
    sends = await asyncio.gather(*(sync_client.post(path, headers=headers, json=body) for _ in range(3)))
    first = sends[0].raise_for_status().json()
    assert first["support_thread_id"]
    denied = await sync_client.post(
        "/sync/api/v1/support/desk", headers=headers, json={"thread_id": first["support_thread_id"]},
    )
    assert denied.status_code == 403
    assert "contact_user_id" not in denied.text
    assert all(r.raise_for_status().json() == first for r in sends)
    questions = await SyncThread.support_questions([first["message_id"]])
    question = questions[first["message_id"]]
    assert question.thread_id == first["support_thread_id"]
    assert question.company_id == company_id
    forbidden = await sync_client.get(f"/sync/api/v1/threads/{question.thread_id}", headers=sync_auth_headers)
    assert forbidden.status_code == 403
    history = await sync_client.get(path, headers=headers)
    assert history.raise_for_status().json()["items"][0]["support_thread_id"] == question.thread_id
    service = require_sync_di().support_registration
    first_task, retry = await asyncio.gather(service.register(question), service.register(question))
    assert first_task.work_item_id == retry.work_item_id
    assert first_task.company_id == "system"
    assert first_task.description == ""
    assert "Вопрос" not in first_task.model_dump_json()
    assert first_task.links == [
        SyncMessageLink(channel_id=channel, message_id=first["message_id"], requester_user_id=author)
    ]
    registered = await SyncThread.get(question.thread_id)
    assert registered is not None and registered.registered_at is not None
    assert registered.support_state == first_task.state
    assert registered.support_updated_at == first_task.updated_at
    latest = await sync_client.get(path, headers=headers)
    row = latest.raise_for_status().json()["items"][0]
    assert row["support_state"] == "open"
    assert first_task.work_item_id not in latest.text
    stale = await SyncThread.apply_support_state(question.thread_id, first_task.state, first_task.updated_at)
    assert not stale
    another = await sync_client.post(path, headers=headers, json={**body, "local_id": str(uuid4())})
    assert another.raise_for_status().json()["support_thread_id"] != question.thread_id
    ids = [question.root_message_id, another.json()["message_id"]]
    result = await sync_client.post("/sync/api/v1/support/previews", headers=headers, json={"message_ids": [*ids, "unknown"]})
    assert result.raise_for_status().json()["previews"] == dict.fromkeys(ids, "Вопрос")
    too_many = await sync_client.post("/sync/api/v1/support/previews", headers=headers, json={"message_ids": ids * 51})
    assert too_many.status_code == 422


@pytest.mark.asyncio
async def test_customer_question_search_limits_scope_before_paging(
    sync_client, sync_auth_headers, sync_auth_headers_user2, outsider_headers,
) -> None:
    marker = uuid4().hex
    owner, peer = sync_auth_headers, sync_auth_headers_user2
    path = "/sync/api/v1/support"

    async def send(headers, *, personal=False, thread=None):
        answer = await sync_client.post(f"{path}/resolve", headers=headers, json={"private": personal})
        channel = answer.raise_for_status().json()["channel_id"]
        response = await sync_client.post(
            f"/sync/api/v1/channels/{channel}/messages", headers=headers,
            json={"contents": [{"type": "text/plain", "data": {"body": f"Вопрос {marker}"}, "order": 0}],
                  "local_id": uuid4().hex, "thread_id": thread},
        )
        return response.raise_for_status().json()

    async def find(headers, scope, *, text=marker, offset=0):
        result = await sync_client.post(
            f"{path}/search", headers=headers, json={"scope": scope, "text": text, "offset": offset, "limit": 1},
        )
        page = result.raise_for_status().json()
        return [row["root_message_id"] for row in page["items"]], page["has_more"]

    shared = await send(owner)
    other = await send(owner)
    private = await send(peer, personal=True)
    await send(outsider_headers[2])
    assert await find(peer, "company") == ([other["message_id"]], True)
    assert await find(peer, "company", offset=1) == ([shared["message_id"]], False)
    assert await find(peer, "mine") == ([private["message_id"]], False)
    assert await find(peer, "mine", text="") == ([private["message_id"]], False)
    assert await find(owner, "mine", text="#" + private["message_id"]) == ([], False)
    assert await find(peer, "company", text="#" + private["message_id"]) == ([], False)
    await send(peer, thread=shared["support_thread_id"])
    assert await find(peer, "mine", text=marker.upper()) == ([private["message_id"]], True)
    assert await find(peer, "mine", offset=1) == ([shared["message_id"]], False)
    for payload, expected in [
        ({"scope": "desk", "text": marker}, 403), ({"scope": "all", "text": marker}, 422),
        ({"scope": "mine", "text": "a" * 161}, 422), ({"text": marker}, 422),
    ]:
        response = await sync_client.post(f"{path}/search", headers=peer, json=payload)
        assert response.status_code == expected


async def test_private_question_excludes_colleague_and_revoked_author(
    sync_client, sync_auth_headers, sync_auth_headers_user2, sync_user2_id: str, company_id: str
) -> None:
    di = require_sync_di()
    path = "/sync/api/v1/support/resolve"
    shared = await sync_client.post(path, headers=sync_auth_headers_user2)
    private = await sync_client.post(path, headers=sync_auth_headers_user2, json={"private": True})
    personal = private.raise_for_status().json()
    channel_id = personal["channel_id"]
    assert channel_id != shared.raise_for_status().json()["channel_id"]
    assert personal["support_requester_id"] == sync_user2_id
    assert personal["is_private"]
    repeat = await sync_client.post(path, headers=sync_auth_headers_user2, json={"private": True})
    assert repeat.raise_for_status().json()["channel_id"] == channel_id
    assert await SyncChannelCompanyGrant.list_company_ids_for_channel_asc(channel_id) == []
    queue = await di.support_registration.ensure_queue()
    viewers = await di.channel_access_service.list_member_user_ids(channel_id)
    assert sync_user2_id in viewers
    assert queue.owner_user_id in viewers
    feed = f"/sync/api/v1/channels/{channel_id}/messages"
    for headers, allowed in ((sync_auth_headers, False), (sync_auth_headers_user2, True)):
        inbox = await sync_client.get("/sync/api/v1/channels/", headers=headers)
        assert any(c["channel_id"] == channel_id for c in inbox.raise_for_status().json()["items"]) is allowed
        read = await sync_client.get(feed, headers=headers)
        assert read.status_code == (200 if allowed else 403)
    sent = await sync_client.post(
        f"/sync/api/v1/channels/{channel_id}/messages", headers=sync_auth_headers_user2,
        json={"contents": [{"type": "text/plain", "data": {"body": "private text"}, "order": 0}]},
    )
    root = sent.raise_for_status().json()["message_id"]
    channels = await sync_client.get("/sync/api/v1/channels/", headers=sync_auth_headers_user2)
    summary = next(row for row in channels.raise_for_status().json()["items"] if row["channel_id"] == channel_id)
    assert summary["last_message_id"] == root
    assert summary.get("last_message_preview") is None
    assert "private text" not in channels.text
    for headers, expected in ((sync_auth_headers, {}), (sync_auth_headers_user2, {root: "private text"})):
        result = await sync_client.post("/sync/api/v1/support/previews", headers=headers, json={"message_ids": [root]})
        assert result.raise_for_status().json()["previews"] == expected
    copied = await sync_client.post(
        f"/sync/api/v1/channels/{channel_id}/messages/{root}/forward", headers=sync_auth_headers_user2,
        json={"from_channel_id": channel_id, "message_id": root, "to_channel_id": shared.json()["channel_id"]},
    )
    assert copied.status_code == 403
    await remove_company_member(di.authz_service, company_id=company_id, user_id=sync_user2_id)
    assert not await di.channel_access_service.can_view(channel_id, user_id=sync_user2_id)
    assert sync_user2_id not in await di.channel_access_service.list_member_user_ids(channel_id)
    for endpoint in (feed, f"{feed}/{root}/address"):
        denied = await sync_client.get(endpoint, headers=sync_auth_headers_user2)
        assert denied.status_code in {403, 404}
        assert "private text" not in denied.text and root not in denied.text
    for target in (channel_id, shared.json()["channel_id"]):
        invite = await SyncChannelInvite.ensure_for_channel(
            target, company_id=company_id, link_token=uuid4().hex, created_by_user_id=sync_user2_id,
        )
        url = f"/sync/api/v1/channel-invites/{invite.link_token}"
        for attempt in (await sync_client.get(url + "/preview", headers=sync_auth_headers_user2),
                        await sync_client.post(url + "/join", headers=sync_auth_headers_user2)):
            assert attempt.status_code == 404
            assert target not in attempt.text and personal["owner_company_name"] not in attempt.text
        assert not await di.channel_access_service.can_view(target, user_id=sync_user2_id)


async def test_audit_has_no_side_effects_and_recovery_preserves_address(sync_client, outsider_headers) -> None:
    company_id, user_id, headers = outsider_headers
    di = require_sync_di()
    service = di.support_channel_service
    assert await service.audit(company_id) == ["missing_shared"]
    assert await service.reconcile_company(company_id, creator_id=None, dry_run=True) == [
        "missing_shared", "missing_creator",
    ]
    with pytest.raises(ValueError, match="conflicts"):
        await service.reconcile_company(company_id, creator_id=None, dry_run=False)
    assert await SyncChannel.list_support_by_channel_id_asc(company_id) == []
    path = "/sync/api/v1/support/resolve"
    shared = (await sync_client.post(path, headers=headers)).raise_for_status().json()["channel_id"]
    private = (await sync_client.post(path, headers=headers, json={"private": True})).raise_for_status().json()["channel_id"]
    assert await service.audit(company_id) == []
    await di.channel_access_service.remove_company_grant(shared, company_id="system")
    _ = await SyncChannelCompanyGrant.ensure_grant(private, company_id, created_by_user_id=user_id)
    for _ in range(2):
        assert sorted(await service.audit(company_id)) == ["grants", "missing_access"]
        assert await SyncChannelCompanyGrant.list_company_ids_for_channel_asc(private) == [company_id]
    assert sorted(await service.reconcile_company(company_id, creator_id=None, dry_run=True)) == [
        "grants", "missing_access",
    ]
    assert sorted(await service.reconcile_company(company_id, creator_id=None, dry_run=False)) == [
        "grants", "missing_access",
    ]
    assert await service.reconcile_company(company_id, creator_id=None, dry_run=False) == []
    channels = await SyncChannel.list_support_by_channel_id_asc(company_id)
    assert {(c.channel_id, c.created_by_user_id, c.support_requester_id) for c in channels} == {
        (shared, user_id, None), (private, user_id, user_id),
    }
    assert await SyncChannelCompanyGrant.list_company_ids_for_channel_asc(private) == []
    assert (await sync_client.post(path, headers=headers)).raise_for_status().json()["channel_id"] == shared
    assert (await sync_client.post(path, headers=headers, json={"private": True})).raise_for_status().json()["channel_id"] == private
    assert await service.audit(company_id) == []
    page = await Company.list_after_by_company_id_asc(company_id, limit=2)
    assert all(c.company_id > company_id for c in page)
    assert [c.company_id for c in page] == sorted(c.company_id for c in page)
