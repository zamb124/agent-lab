"""Квота публичного поиска для анонимов и bypass для залогиненных."""

from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio
from httpx2 import AsyncClient, Response

from apps.frontend.api.public_session_security import (
    PUBLIC_SEARCH_QUOTA_EXHAUSTED_DETAIL,
)
from apps.frontend.di import FrontendDi
from apps.frontend.services.public_search_bootstrap import public_search_publication
from core.models.embed_models import EmbedConfig, EmbedStatus
from core.models.identity_models import SYSTEM_COMPANY_ID, User
from core.search import PUBLIC_SEARCH_SESSION_ISSUER
from core.search.guest_quota import (
    PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT,
    PUBLIC_SEARCH_RESEARCH_QUOTA_COST,
    SearchReservation,
)
from core.types import parse_json_object
from core.utils.tokens import TokenType, get_token_service
from tests.fixtures.auth import seed_principal

# Квота считается по client host (request.client.host). Для параллельной изоляции
# каждый тест получает уникальный client IP через ASGITransport(client=...):
# redis-ключ квоты становится тестовым, воркеры xdist не делят счётчик.


def _session_token(response: Response) -> str:
    token = parse_json_object(response.content)["token"]
    assert isinstance(token, str) and token
    return token


def _public_search_session_headers() -> dict[str, str]:
    return {
        "origin": "http://testserver",
        "referer": "http://testserver/search",
    }


def _public_search_session_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "mode": "quick",
        "origin": "http://testserver",
        "expires_in_seconds": 300,
        "action": "run",
    }
    body.update(overrides)
    return body


@pytest_asyncio.fixture
async def public_search_client_with_auth(public_search_client: AsyncClient, auth_token: str):
    public_search_client.cookies.set("auth_token", auth_token)
    yield public_search_client


@pytest.mark.asyncio
async def test_anonymous_search_quota_allows_twenty_then_rejects(
    public_search_client: AsyncClient,
):
    headers = _public_search_session_headers()
    for index in range(PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT):
        response = await public_search_client.post(
            "/frontend/api/public/search/session",
            headers=headers,
            json=_public_search_session_body(),
        )
        assert response.status_code == 200, f"request {index + 1}: {response.text}"

    exhausted = await public_search_client.post(
        "/frontend/api/public/search/session",
        headers=headers,
        json=_public_search_session_body(),
    )
    assert exhausted.status_code == 429
    assert exhausted.json()["detail"] == PUBLIC_SEARCH_QUOTA_EXHAUSTED_DETAIL


@pytest.mark.asyncio
async def test_auxiliary_session_does_not_consume_search_quota(
    public_search_client: AsyncClient,
):
    headers = _public_search_session_headers()
    for _ in range(PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT):
        response = await public_search_client.post(
            "/frontend/api/public/search/session",
            headers=headers,
            json=_public_search_session_body(),
        )
        assert response.status_code == 200, response.text

    auxiliary = await public_search_client.post(
        "/frontend/api/public/search/session",
        headers=headers,
        json=_public_search_session_body(action="serp"),
    )
    assert auxiliary.status_code == 200, auxiliary.text

    exhausted = await public_search_client.post(
        "/frontend/api/public/search/session",
        headers=headers,
        json=_public_search_session_body(),
    )
    assert exhausted.status_code == 429
    assert exhausted.json()["detail"] == PUBLIC_SEARCH_QUOTA_EXHAUSTED_DETAIL


@pytest.mark.asyncio
async def test_platform_session_user_bypasses_search_quota(
    public_search_client_with_auth: AsyncClient,
):
    headers = _public_search_session_headers()
    for index in range(PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT + 5):
        response = await public_search_client_with_auth.post(
            "/frontend/api/public/search/session",
            headers=headers,
            json=_public_search_session_body(),
        )
        assert response.status_code == 200, f"request {index + 1}: {response.text}"
        token_data = get_token_service().validate_token(_session_token(response))
        assert token_data is not None
        assert token_data.token_type == TokenType.EMBED_SESSION
        assert not token_data.user_id.startswith("search_guest_")
        assert token_data.metadata["issued_by"] == PUBLIC_SEARCH_SESSION_ISSUER


@pytest.mark.asyncio
async def test_serp_more_accepts_platform_session_user(
    public_search_client_with_auth: AsyncClient,
):
    response = await public_search_client_with_auth.post(
        "/frontend/api/public/search/serp/more",
        headers=_public_search_session_headers(),
        json={
            "serp_cache_key": "00000000000000000000000000000000",
            "offset": 10,
            "limit": 10,
        },
    )
    if response.status_code == 403:
        assert response.json()["detail"] != "Недопустимый тип сессии для SERP"


def _serp_click_body() -> dict[str, object]:
    return {
        "query": "тестовый запрос",
        "mode": "quick",
        "url": "https://example.ru/articles/tech",
        "position": 2,
        "provider": "index",
        "search_index_id": "",
        "serp_cache_key": "",
    }


@pytest.mark.asyncio
async def test_anonymous_research_session_costs_five_quota_units(
    public_search_client: AsyncClient,
):
    headers = _public_search_session_headers()
    max_research_runs = PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT // PUBLIC_SEARCH_RESEARCH_QUOTA_COST
    for index in range(max_research_runs):
        response = await public_search_client.post(
            "/frontend/api/public/search/session",
            headers=headers,
            json=_public_search_session_body(mode="research"),
        )
        assert response.status_code == 200, f"request {index + 1}: {response.text}"

    exhausted = await public_search_client.post(
        "/frontend/api/public/search/session",
        headers=headers,
        json=_public_search_session_body(mode="research"),
    )
    assert exhausted.status_code == 429
    assert exhausted.json()["detail"] == PUBLIC_SEARCH_QUOTA_EXHAUSTED_DETAIL


@pytest.mark.asyncio
async def test_anonymous_quick_session_still_costs_one_quota_unit(
    public_search_client: AsyncClient,
):
    headers = _public_search_session_headers()
    for index in range(PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT):
        response = await public_search_client.post(
            "/frontend/api/public/search/session",
            headers=headers,
            json=_public_search_session_body(mode="quick"),
        )
        assert response.status_code == 200, f"request {index + 1}: {response.text}"

    exhausted = await public_search_client.post(
        "/frontend/api/public/search/session",
        headers=headers,
        json=_public_search_session_body(mode="quick"),
    )
    assert exhausted.status_code == 429
    assert exhausted.json()["detail"] == PUBLIC_SEARCH_QUOTA_EXHAUSTED_DETAIL


@pytest.mark.asyncio
async def test_serp_click_rejects_anonymous_without_session(
    public_search_client: AsyncClient,
):
    response = await public_search_client.post(
        "/frontend/api/public/search/serp/click",
        headers=_public_search_session_headers(),
        json=_serp_click_body(),
    )
    assert response.status_code in (401, 403)


@pytest.mark.asyncio
async def test_serp_click_accepts_platform_session_user(
    public_search_client_with_auth: AsyncClient,
):
    response = await public_search_client_with_auth.post(
        "/frontend/api/public/search/serp/click",
        headers=_public_search_session_headers(),
        json=_serp_click_body(),
    )
    if response.status_code == 403:
        assert response.json()["detail"] != "Недопустимый тип сессии для SERP"


@pytest.mark.asyncio
async def test_public_search_preserves_workspace_and_limits_owner_to_guest(
    public_search_client: AsyncClient, frontend_di: FrontendDi, unique_id: str,
) -> None:
    owner = await seed_principal(frontend_di, unique_id=unique_id, roles=["owner"])
    public_search_client.cookies.set("auth_token", owner.token)
    response = await public_search_client.post(
        "/frontend/api/public/search/session",
        headers=_public_search_session_headers(),
        json=_public_search_session_body(),
    )
    assert response.status_code == 200, response.text
    token = get_token_service().validate_token(_session_token(response))
    assert token is not None and token.token_type == TokenType.EMBED_SESSION
    assert token.company_id == SYSTEM_COMPANY_ID
    assert token.user_id == owner.user_id
    assert token.roles == ["guest"]
    persisted = await User.get(owner.user_id)
    assert persisted is not None
    assert persisted.active_company_id == owner.company_id
    assert SYSTEM_COMPANY_ID not in persisted.companies


@pytest.mark.asyncio
async def test_serp_token_cannot_start_a_search_or_upload_files(
    public_search_client: AsyncClient, flows_client: AsyncClient,
) -> None:
    response = await public_search_client.post(
        "/frontend/api/public/search/session", headers=_public_search_session_headers(),
        json=_public_search_session_body(mode="research", action="serp"),
    )
    assert response.status_code == 200
    session = parse_json_object(response.content)
    headers = {"Authorization": f"Bearer {session['token']}", "Origin": "http://testserver", "A2A-Version": "1.0"}
    for method in ("SendMessage", "SendStreamingMessage"):
        rejected = await flows_client.post(
            f"/flows/api/v1/embed/{session['embed_id']}", headers=headers,
            json={"jsonrpc": "2.0", "id": 1, "method": method,
                  "params": {"message": {"messageId": "ask", "role": "ROLE_USER", "parts": [{"text": "Test"}]}}},
        )
        assert rejected.status_code == 403
        assert "Action not permitted" in rejected.text
    upload = await public_search_client.post("/frontend/api/v1/files/uploads", headers=headers, json={})
    assert upload.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "action"), [("source", "run"), ("source", "serp"), ("research", "source")])
async def test_search_action_must_match_publication(
    public_search_client: AsyncClient, mode: str, action: str,
) -> None:
    response = await public_search_client.post(
        "/frontend/api/public/search/session", headers=_public_search_session_headers(),
        json=_public_search_session_body(mode=mode, action=action),
    )
    assert response.status_code in (400, 422)


@pytest.mark.asyncio
async def test_search_reservation_survives_retry_and_has_one_winner(
    public_search_client: AsyncClient, unique_id: str,
) -> None:
    sessions: list[str] = []
    reservations: list[str] = []
    for _ in range(3):
        response = await public_search_client.post(
            "/frontend/api/public/search/session", headers=_public_search_session_headers(),
            json=_public_search_session_body(mode="research", run_id=unique_id),
        )
        assert response.status_code == 200, response.text
        assert response.json()["remaining_units"] == PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT - PUBLIC_SEARCH_RESEARCH_QUOTA_COST
        token = get_token_service().validate_token(_session_token(response))
        assert token is not None
        sid = token.metadata["embed_session_id"]
        assert isinstance(sid, str)
        sessions.append(sid)
        ref = token.metadata["search_reservation_id"]
        assert isinstance(ref, str)
        reservations.append(ref)
    assert len(set(sessions)) == 3 and len(set(reservations)) == 1
    claims = await asyncio.gather(*(SearchReservation.consume(ref) for ref in reservations * 4))
    assert sum(claims) == 1
    duplicate = await public_search_client.post(
        "/frontend/api/public/search/session", headers=_public_search_session_headers(),
        json=_public_search_session_body(mode="research", run_id=unique_id),
    )
    assert duplicate.status_code == 403
    next_run = await public_search_client.post(
        "/frontend/api/public/search/session", headers=_public_search_session_headers(),
        json=_public_search_session_body(),
    )
    assert next_run.json()["remaining_units"] == PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT - PUBLIC_SEARCH_RESEARCH_QUOTA_COST - 1


@pytest.mark.asyncio
async def test_search_cannot_reactivate_a_disabled_publication(
    public_search_client: AsyncClient,
) -> None:
    config = await public_search_publication("deep")
    saved = config.model_copy(deep=True)
    try:
        config.status = EmbedStatus.DISABLED
        _ = await EmbedConfig.set(config)
        issued = await public_search_client.post(
            "/frontend/api/public/search/session", headers=_public_search_session_headers(),
            json=_public_search_session_body(mode="deep"),
        )
        assert issued.status_code == 403
        assert (await public_search_publication("deep")).status == EmbedStatus.DISABLED
    finally:
        _ = await EmbedConfig.set(saved)
