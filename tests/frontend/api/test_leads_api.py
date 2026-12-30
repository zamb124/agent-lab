"""
Frontend leads API: typed storage contract and system-only cursor listing.
"""

from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from httpx2 import AsyncClient

from apps.frontend.api import leads as leads_api
from apps.frontend.seo.pages import PUBLIC_PRODUCT_KEYS, ProductKey
from core.logging import get_logger
from core.models.lead_request import LeadRequest
from core.platform_brand.resolver import resolve_brand
from tests.fixtures.observability_log_capture import (
    caplog_record_dict,
    find_caplog_records,
    info_logging_for_caplog,
)


@pytest.fixture(scope="module", autouse=True)
def _leads_info_logging() -> Generator[None, None, None]:
    """seo.lead_saved пишется на INFO — поднимаем уровень для caplog."""
    with info_logging_for_caplog("pytest-leads-api"):
        leads_api.logger = get_logger("apps.frontend.api.leads")
        yield


def _record(lead_request_id: str, created_at: datetime) -> LeadRequest:
    return LeadRequest(
        lead_request_id=lead_request_id,
        contact_name=f"Lead {lead_request_id}",
        email=None,
        phone="+7 999 000 00 00",
        organization_name=f"Org {lead_request_id}",
        comment="Need a demo",
        job_title="CTO",
        headcount_range="50_199",
        interested_products=[ProductKey.AGENTS.value, ProductKey.NETWORKLE.value],
        created_at=created_at,
    )


@pytest.mark.asyncio
async def test_create_lead_rejects_legacy_payload(frontend_client: AsyncClient) -> None:
    response = await frontend_client.post(
        "/frontend/api/leads",
        json={
            "name": "Legacy Name",
            "email": "legacy@example.com",
            "company": "Legacy Org",
        },
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_create_lead_stores_canonical_record(
    frontend_client: AsyncClient,
    unique_id: str,
) -> None:
    response = await frontend_client.post(
        "/frontend/api/leads",
        json={
            "contact_name": f"Lead {unique_id}",
            "email": f"lead_{unique_id}@example.com",
            "phone": None,
            "organization_name": f"Org {unique_id}",
            "job_title": "CTO",
            "interested_products": ["agents"],
            "comment": "Call me",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert "id" not in body
    lead_request_id = body["lead_request_id"]
    try:
        stored = await LeadRequest.get(lead_request_id)
        assert stored is not None
        assert stored.lead_request_id == lead_request_id
        assert stored.contact_name == f"Lead {unique_id}"
        assert stored.organization_name == f"Org {unique_id}"
    finally:
        _ = await LeadRequest.delete_by_id(lead_request_id)


@pytest.mark.asyncio
async def test_create_lead_accepts_all_registry_products(
    frontend_client: AsyncClient,
    unique_id: str,
) -> None:
    """Все ключи PUBLIC_PAGES kind=product принимаются; список растёт с реестром."""
    response = await frontend_client.post(
        "/frontend/api/leads",
        json={
            "contact_name": f"Lead {unique_id}",
            "email": None,
            "phone": "+7 999 000 00 00",
            "organization_name": f"Org {unique_id}",
            "job_title": None,
            "headcount_range": "1_49",
            "interested_products": list(PUBLIC_PRODUCT_KEYS),
            "comment": None,
        },
    )

    assert response.status_code == 200
    _ = await LeadRequest.delete_by_id(response.json()["lead_request_id"])


@pytest.mark.asyncio
async def test_create_lead_rejects_unknown_product(frontend_client: AsyncClient) -> None:
    response = await frontend_client.post(
        "/frontend/api/leads",
        json={
            "contact_name": "Lead",
            "email": None,
            "phone": "+7 999 000 00 00",
            "organization_name": None,
            "job_title": None,
            "headcount_range": "1_49",
            "interested_products": ["agents", "not_a_product"],
            "comment": None,
        },
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_list_lead_requests_forbidden_for_non_system(frontend_client_with_auth: AsyncClient) -> None:
    response = await frontend_client_with_auth.get("/frontend/api/lead-requests")

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_list_lead_requests_system_cursor_page(
    frontend_client_system: AsyncClient,
    unique_id: str,
) -> None:
    newer_id = f"lead_new_{unique_id}"
    older_id = f"lead_old_{unique_id}"
    base = datetime(2100, 1, 1, tzinfo=timezone.utc)
    newer = _record(newer_id, base + timedelta(seconds=1))
    older = _record(older_id, base)
    try:
        _ = await LeadRequest.set(newer)
        _ = await LeadRequest.set(older)

        first = await frontend_client_system.get(
            "/frontend/api/lead-requests",
            params={"limit": 1},
        )
        assert first.status_code == 200
        first_body = first.json()
        assert first_body["items"][0]["lead_request_id"] == newer_id
        assert first_body["has_more"] is True
        assert first_body["next_cursor"] is not None

        second = await frontend_client_system.get(
            "/frontend/api/lead-requests",
            params={"limit": 1, "cursor": first_body["next_cursor"]},
        )
        assert second.status_code == 200
        second_body = second.json()
        assert second_body["items"][0]["lead_request_id"] == older_id
    finally:
        _ = await LeadRequest.delete_by_id(newer_id)
        _ = await LeadRequest.delete_by_id(older_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("consent", ["active", "revoked", "reconfigured", "missing"])
async def test_create_lead_stores_attribution(
    frontend_client: AsyncClient, unique_id: str, monkeypatch: pytest.MonkeyPatch, consent: str,
) -> None:
    """Проверяем разрешение по журналу сайта до сохранения источника."""
    marketing = resolve_brand("linnex.io").public_site
    monkeypatch.setattr(marketing, "yandex_metrika_id", "123456")
    config = await frontend_client.get("/frontend/api/public/site-bundle")
    assert config.json()["analytics_configured"] is True
    version = config.json()["cookie_consent_text_version"]
    consent_id = None
    if consent != "missing":
        grant = await frontend_client.post("/frontend/api/public/cookie-consent", json={
            "decision": "accept_all", "analytics_allowed": True, "consent_text_version": version, "locale": "ru",
        })
        assert grant.status_code == 200, grant.text
        consent_id = grant.json()["cookie_consent_id"]
    if consent == "revoked":
        refusal = await frontend_client.post("/frontend/api/public/cookie-consent", json={
            "decision": "necessary_only", "analytics_allowed": False, "consent_text_version": version,
            "locale": "ru", "supersedes_cookie_consent_id": consent_id,
        })
        assert refusal.status_code == 200
    if consent == "reconfigured":
        monkeypatch.setattr(marketing, "yandex_metrika_id", "234567")
    response = await frontend_client.post(
        "/frontend/api/leads",
        json={
            "contact_name": f"Lead {unique_id}",
            "email": f"lead_{unique_id}@example.com",
            "phone": None,
            "organization_name": None,
            "job_title": None,
            "headcount_range": "1_49",
            "interested_products": ["agents"],
            "comment": None,
            "cookie_consent_id": consent_id,
            "utm_source": "google",
            "utm_medium": "cpc",
            "utm_campaign": "launch",
            "utm_term": "agents",
            "utm_content": "banner",
            "referer_host": "google.com",
            "landing_path": "/products/linnex",
        },
    )

    assert response.status_code == 200
    lead_request_id = response.json()["lead_request_id"]
    try:
        stored = await LeadRequest.get(lead_request_id)
        assert stored is not None
        if consent != "active":
            assert (stored.utm_source, stored.utm_medium, stored.utm_campaign, stored.utm_term,
                    stored.utm_content, stored.referer_host, stored.landing_path) == (None,) * 7
            return
        assert stored.utm_source == "google"
        assert stored.utm_medium == "cpc"
        assert stored.utm_campaign == "launch"
        assert stored.utm_term == "agents"
        assert stored.utm_content == "banner"
        assert stored.referer_host == "google.com"
        assert stored.landing_path == "/products/linnex"
    finally:
        _ = await LeadRequest.delete_by_id(lead_request_id)


@pytest.mark.asyncio
async def test_create_lead_emits_seo_lead_saved(
    frontend_client: AsyncClient,
    unique_id: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Без согласия метки не попадают в заявку и журналы."""
    response = await frontend_client.post(
        "/frontend/api/leads",
        json={
            "contact_name": f"Lead {unique_id}",
            "email": f"lead_{unique_id}@example.com",
            "phone": None,
            "organization_name": None,
            "job_title": None,
            "headcount_range": "1_49",
            "interested_products": ["agents"],
            "comment": None,
            "utm_source": "chatgpt",
            "utm_medium": None,
            "referer_host": "chatgpt.com",
            "landing_path": "/products/agents",
        },
    )

    assert response.status_code == 200
    lead_request_id = response.json()["lead_request_id"]
    try:
        records = find_caplog_records(caplog, message="seo.lead_saved")
        assert len(records) == 1
        fields = caplog_record_dict(records[0])
        assert fields["lead_request_id"] == lead_request_id
        assert not {"utm_source", "utm_campaign", "utm_medium", "referer_host", "landing_path"}.intersection(fields)
        stored = await LeadRequest.get(lead_request_id)
        assert stored is not None
        assert stored.utm_source is None and stored.referer_host is None and stored.landing_path is None
    finally:
        _ = await LeadRequest.delete_by_id(lead_request_id)


@pytest.mark.asyncio
async def test_create_lead_without_attribution_stores_nulls(
    frontend_client: AsyncClient,
    unique_id: str,
) -> None:
    """Заявка без атрибуции валидна, поля источника — null."""
    response = await frontend_client.post(
        "/frontend/api/leads",
        json={
            "contact_name": f"Lead {unique_id}",
            "email": f"lead_{unique_id}@example.com",
            "phone": None,
            "organization_name": None,
            "job_title": None,
            "headcount_range": "1_49",
            "interested_products": ["agents"],
            "comment": None,
        },
    )

    assert response.status_code == 200
    lead_request_id = response.json()["lead_request_id"]
    try:
        stored = await LeadRequest.get(lead_request_id)
        assert stored is not None
        assert stored.utm_source is None
        assert stored.referer_host is None
        assert stored.landing_path is None
    finally:
        _ = await LeadRequest.delete_by_id(lead_request_id)


@pytest.mark.asyncio
async def test_create_lead_rejects_overlong_attribution(frontend_client: AsyncClient) -> None:
    response = await frontend_client.post(
        "/frontend/api/leads",
        json={
            "contact_name": "Lead",
            "email": "lead@example.com",
            "phone": None,
            "organization_name": None,
            "job_title": None,
            "headcount_range": "1_49",
            "interested_products": ["agents"],
            "comment": None,
            "utm_source": "x" * 201,
        },
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_create_lead_empty_attribution_strings_normalize_to_null(
    frontend_client: AsyncClient,
    unique_id: str,
) -> None:
    """Пустые строки атрибуции нормализуются в null, а не хранятся пустыми."""
    response = await frontend_client.post(
        "/frontend/api/leads",
        json={
            "contact_name": f"Lead {unique_id}",
            "email": f"lead_{unique_id}@example.com",
            "phone": None,
            "organization_name": None,
            "job_title": None,
            "headcount_range": "1_49",
            "interested_products": ["agents"],
            "comment": None,
            "utm_source": "",
            "referer_host": "  ",
        },
    )

    assert response.status_code == 200
    lead_request_id = response.json()["lead_request_id"]
    try:
        stored = await LeadRequest.get(lead_request_id)
        assert stored is not None
        assert stored.utm_source is None
        assert stored.referer_host is None
    finally:
        _ = await LeadRequest.delete_by_id(lead_request_id)
