"""Публичный журнал согласия на cookie."""

from __future__ import annotations

import re
from datetime import timedelta

import pytest
from httpx2 import AsyncClient

from apps.frontend.models import CookieConsentRecord
from core.config.models import LegalRelease
from core.identity.legal_access import analytics_edition, edition
from core.middleware.auth.route_config import RouteMatcher
from core.platform_brand.resolver import require_brand_resolver, resolve_brand
from core.types import parse_json_object
from core.utils.time import utcnow


def _body(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "decision": "necessary_only",
        "analytics_allowed": False,
        "consent_text_version": analytics_edition(resolve_brand("linnex.io")),
        "locale": "ru",
    }
    payload.update(overrides)
    return payload


@pytest.mark.asyncio
async def test_record_cookie_consent_necessary_only(frontend_client: AsyncClient) -> None:
    response = await frontend_client.post(
        "/frontend/api/public/cookie-consent",
        json=_body(),
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["decision"] == "necessary_only"
    assert payload["analytics_allowed"] is False
    assert payload["consent_text_version"] == analytics_edition(resolve_brand("linnex.io"))
    assert payload["locale"] == "ru"
    assert isinstance(payload["cookie_consent_id"], str)
    assert payload["cookie_consent_id"]
    assert all(key not in payload for key in ("ip_hash", "request_id", "user_agent", "brand_host", "apex_domain"))
    record = await CookieConsentRecord.get(payload["cookie_consent_id"])
    assert record and record.brand_host == "linnex.io" and record.apex_domain == "linnex.io"
    assert record.request_id and re.fullmatch(r"[0-9a-f]{64}", record.ip_hash)
    assert payload["supersedes_cookie_consent_id"] is None


@pytest.mark.asyncio
async def test_record_cookie_consent_unprefixed_mirror(frontend_client: AsyncClient) -> None:
    response = await frontend_client.post(
        "/api/public/cookie-consent",
        json=_body(locale="en"),
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["locale"] == "en"
    assert payload["decision"] == "necessary_only"


@pytest.mark.asyncio
async def test_record_cookie_consent_custom_and_supersedes(frontend_client: AsyncClient) -> None:
    first = await frontend_client.post(
        "/frontend/api/public/cookie-consent",
        json=_body(),
    )
    assert first.status_code == 200
    first_id = first.json()["cookie_consent_id"]

    second = await frontend_client.post(
        "/frontend/api/public/cookie-consent",
        json=_body(
            decision="custom",
            analytics_allowed=False,
            supersedes_cookie_consent_id=first_id,
        ),
    )
    assert second.status_code == 200
    payload = second.json()
    assert payload["decision"] == "custom"
    assert payload["supersedes_cookie_consent_id"] == first_id
    assert payload["cookie_consent_id"] != first_id


@pytest.mark.asyncio
async def test_record_cookie_consent_stale_version_conflict(frontend_client: AsyncClient) -> None:
    response = await frontend_client.post(
        "/frontend/api/public/cookie-consent",
        json=_body(consent_text_version="1999-01-01.0"),
    )
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_record_cookie_consent_accept_all_requires_configured_analytics(
    frontend_client: AsyncClient,
) -> None:
    bundle = await frontend_client.get("/frontend/api/public/site-bundle")
    assert bundle.status_code == 200
    configured = bundle.json()["analytics_configured"]
    response = await frontend_client.post(
        "/frontend/api/public/cookie-consent",
        json=_body(decision="accept_all", analytics_allowed=True),
    )
    if configured:
        assert response.status_code == 200
        assert response.json()["decision"] == "accept_all"
        assert response.json()["analytics_allowed"] is True
        return
    assert response.status_code == 400


@pytest.mark.parametrize("decision", ["accept_all", "custom"])
async def test_production_records_choice_without_permitting_analytics_until_release(
    frontend_client: AsyncClient, monkeypatch: pytest.MonkeyPatch, decision: str,
) -> None:
    route = "/frontend/api/public/cookie-consent"
    resolver = require_brand_resolver()
    domain = "linnex.io"
    brand = resolve_brand(domain)
    monkeypatch.setattr(brand.public_site, "yandex_metrika_id", "123456")
    server = resolver.server.model_copy(update={"env": "production", "legal_releases": {}})
    monkeypatch.setattr(resolver, "server", server)
    bundle = await frontend_client.get("/frontend/api/public/site-bundle")
    assert bundle.status_code == 200
    site = parse_json_object(bundle.content)
    assert site["analytics_configured"] is True
    version = site["cookie_consent_text_version"]
    assert isinstance(version, str) and version
    response = await frontend_client.post(route, json=_body(
        decision=decision, analytics_allowed=True, consent_text_version=version,
    ))
    assert response.status_code == 200, response.text
    receipt = parse_json_object(response.content)
    assert receipt["decision"] == decision and receipt["analytics_allowed"] is True
    assert receipt["consent_text_version"] == version
    identifier = receipt["cookie_consent_id"]
    assert isinstance(identifier, str) and identifier
    record = await CookieConsentRecord.get(identifier)
    assert record and record.decision == decision and record.analytics_allowed is True

    payload = {
        "cookie_consent_id": identifier, "consent_text_version": version, "counter_id": "123456",
    }
    check = await frontend_client.post(route + "/check", json=payload)
    assert check.status_code == 200 and check.json() is False
    server.legal_releases[domain] = LegalRelease(
        parties=frozenset({"personal"}), terms_sha256=edition(domain, brand),
        approved_at=utcnow() - timedelta(minutes=5), expires_at=utcnow() + timedelta(minutes=10),
        contracts="2" * 64, security="3" * 64, data_map="4" * 64,
    )
    check = await frontend_client.post(route + "/check", json=payload)
    assert check.status_code == 200 and check.json() is True
    refusal = await frontend_client.post(route, json=_body(supersedes_cookie_consent_id=identifier))
    assert refusal.status_code == 200 and refusal.json()["supersedes_cookie_consent_id"] == identifier
    check = await frontend_client.post(route + "/check", json=payload)
    assert check.status_code == 200 and check.json() is False


@pytest.mark.asyncio
async def test_record_cookie_consent_necessary_only_rejects_analytics(
    frontend_client: AsyncClient,
) -> None:
    response = await frontend_client.post(
        "/frontend/api/public/cookie-consent",
        json=_body(analytics_allowed=True),
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_record_cookie_consent_invalid_locale(frontend_client: AsyncClient) -> None:
    response = await frontend_client.post(
        "/frontend/api/public/cookie-consent",
        json=_body(locale="de"),
    )
    assert response.status_code == 422


async def test_public_grant_check_rechecks_domain_counter_and_revocation(
    frontend_client: AsyncClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    route = "/frontend/api/public/cookie-consent"
    for host in ("linnex.io", "agents-lab.ru"):
        monkeypatch.setattr(resolve_brand(host).public_site, "yandex_metrika_id", "123456")
    grant = await frontend_client.post(route, json=_body(decision="custom", analytics_allowed=True))
    assert grant.status_code == 200, grant.text
    identifier = grant.json()["cookie_consent_id"]
    check = {
        "cookie_consent_id": identifier, "consent_text_version": analytics_edition(resolve_brand("linnex.io")),
        "counter_id": "123456",
    }
    for domain, changes, allowed in (
        ("linnex.io", {}, True),
        ("agents-lab.ru", {}, False),
        ("linnex.io", {"cookie_consent_id": "a" * 36}, False),
        ("linnex.io", {"counter_id": "234567"}, False),
        ("linnex.io", {"consent_text_version": "previous"}, False),
    ):
        result = await frontend_client.post(route + "/check", headers={"Host": domain}, json={**check, **changes})
        assert result.status_code == 200 and result.json() is allowed, result.text
        assert "no-store" in result.headers["cache-control"]
    with monkeypatch.context() as changes_to_site:
        changes_to_site.setattr(resolve_brand("linnex.io").public_site, "yandex_metrika_id", "234567")
        bundle = await frontend_client.get("/frontend/api/public/site-bundle")
        updated = bundle.json()["cookie_consent_text_version"]
        assert updated != check["consent_text_version"]
        for version in (updated, check["consent_text_version"]):
            result = await frontend_client.post(route + "/check", json={
                **check, "counter_id": "234567", "consent_text_version": version,
            })
            assert result.status_code == 200 and result.json() is False
        stale = await frontend_client.post(route, json=_body(
            decision="accept_all", analytics_allowed=True, consent_text_version=check["consent_text_version"],
        ))
        assert stale.status_code == 409
    refusal = await frontend_client.post(route, json=_body(supersedes_cookie_consent_id=identifier))
    assert refusal.status_code == 200
    for target in (identifier, refusal.json()["cookie_consent_id"]):
        response = await frontend_client.post(route + "/check", json={**check, "cookie_consent_id": target})
        assert response.status_code == 200 and response.json() is False
    invalid = await frontend_client.post(route, json=_body(decision="custom", analytics_allowed="true"))
    assert invalid.status_code == 422


def test_route_matcher_marks_cookie_consent_api_anonymous() -> None:
    matcher = RouteMatcher()
    for path in (
        "/api/public/cookie-consent/check",
        "/frontend/api/public/cookie-consent/check",
        "/cookies",
        "/consent/cookies",
        "/api/public/cookie-consent",
        "/frontend/api/public/cookie-consent",
    ):
        rule = matcher.match(path)
        assert rule is not None, f"No route rule for {path}"
        assert rule.context_type == "anonymous"
        assert rule.auth_required is False
