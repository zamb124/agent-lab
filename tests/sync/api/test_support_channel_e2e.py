"""E2E канала поддержки: ленивый resolve, каскады FGA, изоляция, internal init (sync.mdc)."""

from __future__ import annotations

import pytest
import pytest_asyncio

from apps.sync.models.channel import SyncChannel
from apps.sync.models.channel_company_grant import SyncChannelCompanyGrant
from core.authz.company_sync import remove_company_member
from core.authz.models import AuthzObject, AuthzSubject
from core.authz.types import AuthzRelation, AuthzSubjectKind
from core.models.identity_models import Company, User
from core.utils.tokens import get_token_service
from tests.fixtures.auth import set_test_company_member_roles
from tests.sync.conftest import require_sync_di

pytestmark = [pytest.mark.timeout(120)]


@pytest_asyncio.fixture()
async def outsider_headers(
    sync_database: None,
    unique_id: str,
) -> tuple[str, str, dict[str, str]]:
    """Посторонняя компания без отношения к поддержке: (company_id, user_id, headers)."""
    _ = sync_database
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
    sync_db_clean: None,
    company_id: str,
) -> None:
    r1 = await sync_client.post("/sync/api/v1/support/resolve", headers=sync_auth_headers)
    assert r1.status_code == 200, r1.text
    body1 = r1.json()
    assert body1["type"] == "support"
    channel_id = body1["channel_id"]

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
    sync_db_clean: None,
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
    sync_db_clean: None,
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
    sync_db_clean: None,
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
    sync_db_clean: None,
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
    sync_db_clean: None,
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
