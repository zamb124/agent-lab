"""Mobile browser return. No provider traffic or real accounts."""

import hashlib
import secrets
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx2 import ASGITransport, AsyncClient

from core.identity.auth_service import AuthService
from core.models.identity_models import AuthProvider, AuthRequest, AuthResult, AuthSession, User
from core.models.identity_models.contracts import MobileLogin
from tests.fixtures.login_policy import regional_login


@pytest.mark.asyncio
async def test_mobile_return_is_bound_to_attempt_and_single_use(frontend_di):
    service = frontend_di.auth_service
    verifier = secrets.token_hex(32)
    login = MobileLogin(app_id="io.linnex.agents.app", challenge=hashlib.sha256(verifier.encode()).hexdigest())
    pending = AuthRequest(provider=AuthProvider.APPLE, state="example-state", code="example-code",
                          oauth_first_login_user_json='{"name": "test"}')
    callback = urlsplit(await service.defer_mobile_login(pending, login))
    assert (callback.scheme, callback.netloc) == (login.app_id, "login")
    query = parse_qs(callback.query)
    assert set(query) == {"ticket"}
    ticket, = query["ticket"]
    assert await service.consume_mobile_login(ticket, secrets.token_hex(32)) is None
    assert await service.consume_mobile_login(ticket, verifier) == pending
    assert await service.consume_mobile_login(ticket, verifier) is None


@pytest.mark.asyncio
async def test_mobile_login_entrypoints(frontend_app, tmp_path):
    with regional_login(tmp_path):
        async with AsyncClient(transport=ASGITransport(app=frontend_app), base_url="https://linnex.io",
                               headers={"X-Forwarded-For": "8.8.8.8"}) as client:
            path = "/frontend/api/auth/login/google"
            unknown = await client.get(path, params={"mobile_app": "unknown.app", "challenge": "a" * 64})
            assert unknown.status_code == 400, unknown.text[:160]
            invalid = await client.get(path, params={"mobile_app": "io.linnex.app", "challenge": "invalid"})
            assert invalid.status_code == 400
            expired = await client.post("/frontend/api/auth/login/mobile/complete", json={"ticket": "a" * 43, "verifier": "a" * 64})
            assert expired.status_code == 400, expired.text[:160]
            started = await client.get(path, params={"mobile_app": "io.linnex.app", "challenge": "a" * 64})
            assert started.status_code == 200, started.text[:160]
            state, = parse_qs(urlsplit(started.json()["auth_url"]).query)["state"]
            redirect = await client.get("/auth/callback/google", params={"state": state, "code": "example"})
            assert redirect.status_code == 303
            assert redirect.headers["location"].startswith("io.linnex.app://login?ticket=")
            assert "set-cookie" not in redirect.headers


@pytest.mark.asyncio
@pytest.mark.parametrize("app_id, origin, path", [
    ("io.linnex.app", "https://linnex.io", "/dashboard"),
    ("io.linnex.agents.app", "https://linnex.io", "/flows/"),
    ("io.linnex.agents.app", "https://linnex.io", "/flows/chat?thread=test"),
    ("io.linnex.app", "https://team.linnex.io", "/ai-router/providers?capability=llm_chat&builtin=anthropic"),
])
async def test_mobile_completion_sets_session_without_navigation(frontend_app, monkeypatch, app_id, origin, path, tmp_path):
    async def exchange(_service: AuthService, request: AuthRequest) -> AuthResult:
        assert request.code == "example"
        return AuthResult(
            success=True,
            user=User(user_id="test", name="Test"),
            session=AuthSession(session_id="session", user_id="test", provider=request.provider),
            token="test-token",
        )

    monkeypatch.setattr(AuthService, "complete_auth", exchange)
    verifier = secrets.token_hex(32)
    params = {"mobile_app": app_id, "return_path": path, "challenge": hashlib.sha256(verifier.encode()).hexdigest()}
    with regional_login(tmp_path):
        async with AsyncClient(transport=ASGITransport(app=frontend_app), base_url=origin,
                               headers={"X-Forwarded-For": "8.8.8.8"}) as client:
            started = await client.get("/frontend/api/auth/login/google", params=params)
            state, = parse_qs(urlsplit(started.json()["auth_url"]).query)["state"]
            callback = await client.get("/auth/callback/google", params={"state": state, "code": "example"})
            url = urlsplit(callback.headers["location"])
            assert (url.scheme, url.hostname) == (app_id, "login")
            assert "set-cookie" not in callback.headers
            proof = {"ticket": parse_qs(url.query)["ticket"][0], "verifier": verifier}
            endpoint = "/frontend/api/auth/login/mobile/complete"
            completed = await client.post(endpoint, json=proof)
            assert completed.status_code == 200
            assert "location" not in completed.headers
            assert completed.headers["cache-control"] == "no-store"
            assert completed.json() == {"redirect_url": origin + path}
            assert completed.cookies["session_id"] == "session"
            assert (await client.post(endpoint, json=proof)).status_code == 400
