"""Кросс-компанейская изоляция sync — постоянный deny-matrix (sync.mdc).

FGA — единственный объектный ACL канала. Пользователь компании C без гранта
на канале компании A получает deny на каждой объектной операции; выпадение
любой строки матрицы — красный CI. Позитивная матрица: прямой грант member
открывает тот же контур (каскадный сценарий кросс-компанейских чатов).
"""

from __future__ import annotations

import pytest
import pytest_asyncio

from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from core.models.identity_models import Company, User
from core.utils.tokens import get_token_service
from tests.fixtures.auth import set_test_company_member_roles
from tests.sync.api._helpers import create_topic_channel_via_http
from tests.sync.conftest import require_sync_di

pytestmark = [pytest.mark.timeout(120)]


@pytest_asyncio.fixture()
async def stranger_headers(
    sync_database: None,
    unique_id: str,
) -> tuple[str, dict[str, str]]:
    """Компания C и её пользователь — полностью посторонние компании A теста."""
    _ = sync_database
    di = require_sync_di()
    company_c_id = f"test_company_c_{unique_id}"
    user_c_id = f"sync_stranger_{unique_id}"
    company = Company(
        company_id=company_c_id,
        name=f"Stranger {company_c_id}",
        owner_user_id=user_c_id,
        members={user_c_id: ["owner", "admin"]},
        balance=1000.0,
    )
    await Company.set(company)
    await set_test_company_member_roles(
        di.authz_service,
        company_id=company_c_id,
        user_id=user_c_id,
        roles=["owner", "admin"],
    )
    user = User(
        user_id=user_c_id,
        name="Stranger",
        emails=[f"{user_c_id}@test.local"],
        companies={company_c_id: ["owner", "admin"]},
        active_company_id=company_c_id,
    )
    await User.set(user)
    token = get_token_service().create_token(user_c_id, company_id=company_c_id)
    return user_c_id, {"Authorization": f"Bearer {token}"}


async def _deny_matrix(
    sync_client,
    headers: dict[str, str],
    channel_id: str,
) -> list[str]:
    """Прогоняет объектные операции постороннего; возвращает нарушения (пусто = изоляция)."""
    violations: list[str] = []

    async def expect_deny(label: str, method: str, url: str, **kwargs: object) -> None:
        r = await getattr(sync_client, method)(url, headers=headers, **kwargs)
        if r.status_code not in (403, 404):
            violations.append(f"{label}: {r.status_code} {r.text[:200]}")

    await expect_deny("channel get", "get", f"/sync/api/v1/channels/{channel_id}")
    await expect_deny("channel members", "get", f"/sync/api/v1/channels/{channel_id}/members")
    await expect_deny("messages list", "get", f"/sync/api/v1/channels/{channel_id}/messages")
    await expect_deny(
        "message send",
        "post",
        f"/sync/api/v1/channels/{channel_id}/messages",
        json={
            "thread_id": None,
            "parent_message_id": None,
            "contents": [{"type": "text/plain", "order": 0, "data": {"body": "intrusion"}}],
        },
    )
    await expect_deny(
        "channel update",
        "patch",
        f"/sync/api/v1/channels/{channel_id}",
        json={"name": "pwned"},
    )
    await expect_deny(
        "typing",
        "post",
        f"/sync/api/v1/channels/{channel_id}/typing",
        json={"channel_id": channel_id, "typing": True, "thread_id": None},
    )
    await expect_deny("read mark", "post", f"/sync/api/v1/channels/{channel_id}/read")
    return violations


@pytest.mark.asyncio
async def test_cross_company_stranger_denied_everywhere(
    sync_client,
    sync_auth_headers: dict[str, str],
    stranger_headers: tuple[str, dict[str, str]],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _user_c_id, c_headers = stranger_headers
    channel_id = await create_topic_channel_via_http(
        sync_client,
        sync_auth_headers,
        company_id=company_id,
        unique_id=unique_id,
        suffix="xco",
        channel_name="CompanyA channel",
    )
    violations = await _deny_matrix(sync_client, c_headers, channel_id)
    assert violations == []


@pytest.mark.asyncio
async def test_cross_company_channel_invisible_in_inbox(
    sync_client,
    sync_auth_headers: dict[str, str],
    stranger_headers: tuple[str, dict[str, str]],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    _user_c_id, c_headers = stranger_headers
    channel_id = await create_topic_channel_via_http(
        sync_client,
        sync_auth_headers,
        company_id=company_id,
        unique_id=unique_id,
        suffix="xci",
        channel_name="HiddenChannel",
    )
    r = await sync_client.get("/sync/api/v1/channels/", headers=c_headers)
    assert r.status_code == 200, r.text
    ids = [row["channel_id"] for row in r.json()["items"]]
    assert channel_id not in ids


@pytest.mark.asyncio
async def test_cross_company_direct_member_grant_opens_channel(
    sync_client,
    sync_auth_headers: dict[str, str],
    stranger_headers: tuple[str, dict[str, str]],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Позитивная матрица: прямой FGA-грант member пользователю компании C
    открывает чтение и отправку в канале компании A (база кросс-компанейских чатов)."""
    user_c_id, c_headers = stranger_headers
    channel_id = await create_topic_channel_via_http(
        sync_client,
        sync_auth_headers,
        company_id=company_id,
        unique_id=unique_id,
        suffix="xcp",
        channel_name="SharedChannel",
    )
    di = require_sync_di()
    access = SyncChannelAccessService(di.authz_service)
    await access.set_member(channel_id, user_id=user_c_id, relation="member")
    # Join-flow материализует member-строку участника (tenant — компания канала);
    # зеркало каскадных грантов в едином инбоксе — работа среза 2.
    from apps.sync.models.channel import SyncChannel
    from apps.sync.models.channel_member import SyncChannelMember

    channel_row = await SyncChannel.get(channel_id)
    assert channel_row is not None
    await SyncChannelMember.ensure_member(channel_id, user_c_id, company_id=channel_row.company_id)

    r = await sync_client.get(f"/sync/api/v1/channels/{channel_id}/members", headers=c_headers)
    assert r.status_code == 200, r.text

    r = await sync_client.post(
        f"/sync/api/v1/channels/{channel_id}/messages",
        headers=c_headers,
        json={
            "thread_id": None,
            "parent_message_id": None,
            "contents": [
                {"type": "text/plain", "order": 0, "data": {"body": "hello from company C"}}
            ],
        },
    )
    assert r.status_code in (200, 201), r.text

    r = await sync_client.get(f"/sync/api/v1/channels/{channel_id}/messages", headers=c_headers)
    assert r.status_code == 200, r.text
    assert any("hello from company C" in str(item) for item in r.json()["items"])

    r = await sync_client.get("/sync/api/v1/channels/", headers=c_headers)
    assert r.status_code == 200, r.text
    ids = [row["channel_id"] for row in r.json()["items"]]
    assert channel_id in ids

    # revoke — канал снова закрыт
    await access.remove_member(channel_id, user_id=user_c_id)
    violations = await _deny_matrix(sync_client, c_headers, channel_id)
    assert violations == []
