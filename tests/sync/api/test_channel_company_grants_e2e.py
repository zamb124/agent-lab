"""E2E каскадных грантов компаний: общий механизм кросс-компанейских каналов.

`company:{id}#member` → member канала открывает доступ всей компании без
member-строки: инбокс через unified-перечисление грантов, чтение/отправка —
чисто по FGA TTU. Отзыв субдомена закрывает доступ (sync.mdc).
"""

from __future__ import annotations

import pytest

from apps.sync.models.channel_company_grant import SyncChannelCompanyGrant
from apps.sync.models.channel_member import SyncChannelMember
from tests.sync.api._helpers import create_topic_channel_via_http, make_company_user

pytestmark = [pytest.mark.timeout(120)]


async def _put_grants(
    sync_client, headers: dict[str, str], channel_id: str, subdomains: list[str]
) -> dict:
    r = await sync_client.put(
        f"/sync/api/v1/channels/{channel_id}/company-grants",
        headers=headers,
        json={"subdomains": subdomains},
    )
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.asyncio
async def test_cascade_grant_opens_channel_without_member_row(
    sync_client,
    sync_auth_headers: dict[str, str],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Админ канала выдаёт грант компании B по subdomain: пользователь B читает,
    пишет и видит канал в инбоксе БЕЗ member-строки — только каскад FGA."""
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers,
        company_id=company_id, unique_id=unique_id, suffix="casc", channel_name="cascade_ch",
    )
    guest_company_id, guest_user_id, guest_headers = await make_company_user(unique_id, "cascader")
    guest_subdomain = f"cascader-{unique_id}".replace("_", "-")

    body = await _put_grants(sync_client, sync_auth_headers, channel_id, [guest_subdomain])
    assert body["channel_id"] == channel_id
    assert guest_company_id in body["company_ids"], body

    # SQL-зеркало гранта записано.
    grants = await SyncChannelCompanyGrant.list_all_by_channel_id_asc(limit=None)
    assert any(
        g.channel_id == channel_id and g.company_id == guest_company_id for g in grants
    ), "грант обязан быть в зеркале sync_channel_company_grants"

    # member-строки НЕТ — доступ чисто каскадный.
    assert await SyncChannelMember.find_membership(channel_id, guest_user_id) is None

    # Инбокс гостя содержит канал через unified-перечисление грантов.
    inbox = await sync_client.get("/sync/api/v1/channels/", headers=guest_headers)
    assert inbox.status_code == 200, inbox.text
    ids = [c["channel_id"] for c in inbox.json()["items"]]
    assert channel_id in ids, "каскадный канал обязан быть в инбоксе без member-строки"

    # Чтение и отправка — по FGA TTU company#member.
    mr = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/messages", headers=guest_headers
    )
    assert mr.status_code == 200, mr.text
    sr = await sync_client.post(
        f"/sync/api/v1/channels/{channel_id}/messages",
        headers=guest_headers,
        json={
            "thread_id": None,
            "parent_message_id": None,
            "contents": [{"type": "text/plain", "order": 0, "data": {"body": "cascade hello"}}],
        },
    )
    assert sr.status_code == 201, sr.text

    # list_grants отражает состояние.
    lr = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/company-grants", headers=sync_auth_headers
    )
    assert lr.status_code == 200, lr.text
    assert guest_company_id in lr.json()["company_ids"]
    assert guest_subdomain in lr.json()["subdomains"]


@pytest.mark.asyncio
async def test_cascade_revoke_closes_access(
    sync_client,
    sync_auth_headers: dict[str, str],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Отзыв гранта (пустой список subdomains) закрывает чтение и инбокс."""
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers,
        company_id=company_id, unique_id=unique_id, suffix="revoke", channel_name="revoke_ch",
    )
    _gc, _gu, guest_headers = await make_company_user(unique_id, "revokee")
    guest_subdomain = f"revokee-{unique_id}".replace("_", "-")

    await _put_grants(sync_client, sync_auth_headers, channel_id, [guest_subdomain])
    mr = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/messages", headers=guest_headers
    )
    assert mr.status_code == 200, "до отзыва доступ обязан быть"

    await _put_grants(sync_client, sync_auth_headers, channel_id, [])

    after = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/messages", headers=guest_headers
    )
    assert after.status_code in (403, 404), after.text
    inbox = await sync_client.get("/sync/api/v1/channels/", headers=guest_headers)
    ids = [c["channel_id"] for c in inbox.json()["items"]]
    assert channel_id not in ids, "после отзыва канал обязан исчезнуть из инбокса"


@pytest.mark.asyncio
async def test_grants_update_denied_for_non_admin_and_stranger(
    sync_client,
    sync_auth_headers: dict[str, str],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Посторонний не может ни читать, ни менять гранты канала."""
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers,
        company_id=company_id, unique_id=unique_id, suffix="gdeny", channel_name="gdeny_ch",
    )
    _sc, _su, stranger_headers = await make_company_user(unique_id, "grstranger")

    lr = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/company-grants", headers=stranger_headers
    )
    assert lr.status_code in (403, 404), lr.text
    ur = await sync_client.put(
        f"/sync/api/v1/channels/{channel_id}/company-grants",
        headers=stranger_headers,
        json={"subdomains": []},
    )
    assert ur.status_code in (403, 404), ur.text


@pytest.mark.asyncio
async def test_grants_unknown_subdomain_rejected(
    sync_client,
    sync_auth_headers: dict[str, str],
    sync_db_clean: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Неизвестный subdomain компании — ws_invalid_payload, грант не записывается."""
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers,
        company_id=company_id, unique_id=unique_id, suffix="badsub", channel_name="badsub_ch",
    )
    r = await sync_client.put(
        f"/sync/api/v1/channels/{channel_id}/company-grants",
        headers=sync_auth_headers,
        json={"subdomains": [f"no-such-{unique_id}"]},
    )
    assert r.status_code == 400, r.text
    lr = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/company-grants", headers=sync_auth_headers
    )
    assert lr.json()["company_ids"] == []


@pytest.mark.asyncio
async def test_support_channel_grants_frozen_by_provisioning(
    sync_client,
    sync_auth_headers: dict[str, str],
    sync_db_clean: None,
    unique_id: str,
) -> None:
    """Гранты support-канала заморожены провижинингом (sync.mdc): редактирование
    отклоняется — иначе клиент открывал бы свою поддержку посторонним компаниям."""
    rr = await sync_client.post("/sync/api/v1/support/resolve", headers=sync_auth_headers)
    assert rr.status_code == 200, rr.text
    channel_id = rr.json()["channel_id"]

    # Чтение прозрачно для админа — видны провижининг-каскады.
    lr = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/company-grants", headers=sync_auth_headers
    )
    assert lr.status_code == 200, lr.text
    assert lr.json()["company_ids"] != [], "провижининг выставляет каскады клиента и system"

    # Редактирование заморожено.
    ur = await sync_client.put(
        f"/sync/api/v1/channels/{channel_id}/company-grants",
        headers=sync_auth_headers,
        json={"subdomains": []},
    )
    assert ur.status_code == 400, ur.text

    # Состояние не изменилось.
    after = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/company-grants", headers=sync_auth_headers
    )
    assert after.json()["company_ids"] == lr.json()["company_ids"]
