"""E2E ссылок-приглашений каналов: settings, preview, join, whitelist, rotate (sync.mdc)."""

from __future__ import annotations

import pytest
import pytest_asyncio

from apps.sync.models.channel_invite import SyncChannelInvite
from apps.sync.models.channel_member import SyncChannelMember
from core.models.identity_models import Company, User
from core.utils.tokens import get_token_service
from tests.fixtures.auth import set_test_company_member_roles
from tests.sync.api._helpers import create_topic_channel_via_http
from tests.sync.conftest import require_sync_di

pytestmark = [pytest.mark.timeout(120)]


async def _make_company_user(
    unique_id: str,
    label: str,
) -> tuple[str, str, dict[str, str]]:
    """Компания с subdomain и пользователь-владелец: (company_id, user_id, headers)."""
    di = require_sync_di()
    company_id = f"test_company_{label}_{unique_id}"
    user_id = f"sync_{label}_{unique_id}"
    await Company.set(
        Company(
            company_id=company_id,
            name=f"{label} {company_id}",
            owner_user_id=user_id,
            members={user_id: ["owner", "admin"]},
            balance=1000.0,
            subdomain=f"{label}-{unique_id}".replace("_", "-"),
        )
    )
    await set_test_company_member_roles(
        di.authz_service, company_id=company_id, user_id=user_id, roles=["owner", "admin"]
    )
    await User.set(
        User(
            user_id=user_id,
            name=label,
            emails=[f"{user_id}@test.local"],
            companies={company_id: ["owner", "admin"]},
            active_company_id=company_id,
        )
    )
    token = get_token_service().create_token(user_id, company_id=company_id)
    return company_id, user_id, {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture()
async def guest(sync_database: None, unique_id: str) -> tuple[str, str, dict[str, str]]:
    _ = sync_database
    return await _make_company_user(unique_id, "guest")


@pytest_asyncio.fixture()
async def other(sync_database: None, unique_id: str) -> tuple[str, str, dict[str, str]]:
    _ = sync_database
    return await _make_company_user(unique_id, "other")


async def _enable_invite(
    sync_client,
    headers: dict[str, str],
    channel_id: str,
    *,
    allowed_subdomains: list[str] | None = None,
) -> dict:
    r = await sync_client.put(
        f"/sync/api/v1/channels/{channel_id}/invite",
        headers=headers,
        json={
            "invite_enabled": True,
            "allowed_subdomains": allowed_subdomains or [],
            "rotate": False,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


async def _join_link_token(channel_id: str) -> str:
    invite = await SyncChannelInvite.for_channel(channel_id)
    assert invite is not None
    return invite.link_token


@pytest.mark.asyncio
async def test_invite_settings_flow(
    sync_client,
    sync_auth_headers: dict[str, str],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers, company_id=company_id, unique_id=unique_id, suffix="inv"
    )
    body = await _enable_invite(sync_client, sync_auth_headers, channel_id)
    assert body["invite_enabled"] is True
    assert body["channel_id"] == channel_id

    got = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/invite", headers=sync_auth_headers
    )
    assert got.status_code == 200, got.text
    assert got.json()["invite_enabled"] is True


@pytest.mark.asyncio
async def test_invite_join_cross_company_opens_channel(
    sync_client,
    sync_auth_headers: dict[str, str],
    guest: tuple[str, str, dict[str, str]],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Полный путь: владелец A включает ссылку → гость компании C join → читает и пишет."""
    _gc, guest_user_id, guest_headers = guest
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers, company_id=company_id, unique_id=unique_id, suffix="join"
    )
    await _enable_invite(sync_client, sync_auth_headers, channel_id)
    link_token = await _join_link_token(channel_id)

    preview = await sync_client.get(
        f"/sync/api/v1/channel-invites/{link_token}/preview", headers=guest_headers
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["channel_id"] == channel_id
    assert preview.json()["already_member"] is False

    join = await sync_client.post(
        f"/sync/api/v1/channel-invites/{link_token}/join", headers=guest_headers
    )
    assert join.status_code == 200, join.text
    assert join.json()["channel_id"] == channel_id

    membership = await SyncChannelMember.find_membership(channel_id, guest_user_id)
    assert membership is not None, "join обязан материализовать member-строку"
    assert membership.company_id == company_id, "member-строка — tenant канала, не гостя"

    messages = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/messages", headers=guest_headers
    )
    assert messages.status_code == 200, messages.text

    send = await sync_client.post(
        f"/sync/api/v1/channels/{channel_id}/messages",
        headers=guest_headers,
        json={
            "thread_id": None,
            "parent_message_id": None,
            "contents": [{"type": "text/plain", "order": 0, "data": {"body": "hi from guest"}}],
        },
    )
    assert send.status_code in (200, 201), send.text

    inbox = await sync_client.get("/sync/api/v1/channels/", headers=guest_headers)
    assert inbox.status_code == 200, inbox.text
    ids = [item["channel_id"] for item in inbox.json()["items"]]
    assert channel_id in ids, "после join канал обязан быть в инбоксе гостя"

    # повторный join идемпотентен
    rejoin = await sync_client.post(
        f"/sync/api/v1/channel-invites/{link_token}/join", headers=guest_headers
    )
    assert rejoin.status_code == 200, rejoin.text


@pytest.mark.asyncio
async def test_invite_whitelist_denies_foreign_company(
    sync_client,
    sync_auth_headers: dict[str, str],
    guest: tuple[str, str, dict[str, str]],
    other: tuple[str, str, dict[str, str]],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Whitelist по subdomain: компании вне списка — forbidden, внутри — join проходит."""
    _gc, _gu, guest_headers = guest
    _oc, _ou, other_headers = other
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers, company_id=company_id, unique_id=unique_id, suffix="wl"
    )
    await _enable_invite(
        sync_client,
        sync_auth_headers,
        channel_id,
        allowed_subdomains=[f"other-{unique_id}".replace("_", "-")],
    )
    link_token = await _join_link_token(channel_id)

    denied = await sync_client.post(
        f"/sync/api/v1/channel-invites/{link_token}/join", headers=guest_headers
    )
    assert denied.status_code == 403, denied.text

    allowed = await sync_client.post(
        f"/sync/api/v1/channel-invites/{link_token}/join", headers=other_headers
    )
    assert allowed.status_code == 200, allowed.text


@pytest.mark.asyncio
async def test_invite_rotate_invalidates_rotated_out_token(
    sync_client,
    sync_auth_headers: dict[str, str],
    guest: tuple[str, str, dict[str, str]],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _gc, _gu, guest_headers = guest
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers, company_id=company_id, unique_id=unique_id, suffix="rot"
    )
    await _enable_invite(sync_client, sync_auth_headers, channel_id)
    rotated_out_token = await _join_link_token(channel_id)

    rotated = await sync_client.put(
        f"/sync/api/v1/channels/{channel_id}/invite",
        headers=sync_auth_headers,
        json={"invite_enabled": True, "allowed_subdomains": [], "rotate": True},
    )
    assert rotated.status_code == 200, rotated.text
    rotated_fresh_token = await _join_link_token(channel_id)
    assert rotated_fresh_token != rotated_out_token, "rotate обязан сменить link_token"

    stale = await sync_client.get(
        f"/sync/api/v1/channel-invites/{rotated_out_token}/preview", headers=guest_headers
    )
    assert stale.status_code in (404, 410), stale.text

    fresh = await sync_client.get(
        f"/sync/api/v1/channel-invites/{rotated_fresh_token}/preview", headers=guest_headers
    )
    assert fresh.status_code == 200, fresh.text


@pytest.mark.asyncio
async def test_invite_disabled_rejects_join(
    sync_client,
    sync_auth_headers: dict[str, str],
    guest: tuple[str, str, dict[str, str]],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _gc, _gu, guest_headers = guest
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers, company_id=company_id, unique_id=unique_id, suffix="off"
    )
    await _enable_invite(sync_client, sync_auth_headers, channel_id)
    link_token = await _join_link_token(channel_id)

    disabled = await sync_client.put(
        f"/sync/api/v1/channels/{channel_id}/invite",
        headers=sync_auth_headers,
        json={"invite_enabled": False, "allowed_subdomains": [], "rotate": False},
    )
    assert disabled.status_code == 200, disabled.text

    join = await sync_client.post(
        f"/sync/api/v1/channel-invites/{link_token}/join", headers=guest_headers
    )
    assert join.status_code in (403, 404), join.text


@pytest.mark.asyncio
async def test_support_channel_invites_forbidden(
    sync_client,
    sync_auth_headers: dict[str, str],
    sync_db_clean: None,
) -> None:
    """Support-канал заморожен провижинингом: invite-настройки недоступны."""
    r = await sync_client.post("/sync/api/v1/support/resolve", headers=sync_auth_headers)
    assert r.status_code == 200, r.text
    channel_id = r.json()["channel_id"]

    put = await sync_client.put(
        f"/sync/api/v1/channels/{channel_id}/invite",
        headers=sync_auth_headers,
        json={"invite_enabled": True, "allowed_subdomains": [], "rotate": False},
    )
    assert put.status_code in (400, 403, 422), put.text
