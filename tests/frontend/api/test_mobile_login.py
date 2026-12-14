"""Mobile browser return. No provider traffic or real accounts."""

import hashlib
import secrets
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx2 import ASGITransport, AsyncClient

from core.models.identity_models import AuthProvider, AuthRequest
from core.models.identity_models.contracts import MobileLogin


@pytest.mark.asyncio
async def test_mobile_return_is_bound_to_attempt_and_single_use(frontend_di):
    service = frontend_di.auth_service
    verifier = secrets.token_hex(32)
    login = MobileLogin(app_id="io.linnex-agents.app", challenge=hashlib.sha256(verifier.encode()).hexdigest())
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
async def test_mobile_login_entrypoints(frontend_app):
    async with AsyncClient(transport=ASGITransport(app=frontend_app), base_url="https://linnex.io") as client:
        path = "/frontend/api/auth/login/google"
        unknown = await client.get(path, params={"mobile_app": "unknown.app", "challenge": "a" * 64})
        assert unknown.status_code == 400, unknown.text[:160]
        invalid = await client.get(path, params={"mobile_app": "io.linnex.app", "challenge": "invalid"})
        assert invalid.status_code == 400
        expired = await client.post("/frontend/api/auth/login/mobile/complete", data={"ticket": "a" * 43, "verifier": "a" * 64})
        assert expired.status_code == 400, expired.text[:160]
        started = await client.get(path, params={"mobile_app": "io.linnex.app", "challenge": "a" * 64})
        assert started.status_code == 200, started.text[:160]
        state, = parse_qs(urlsplit(started.json()["auth_url"]).query)["state"]
        redirect = await client.get("/auth/callback/google", params={"state": state, "code": "example"})
        assert redirect.status_code == 303
        assert redirect.headers["location"].startswith("io.linnex.app://login?ticket=")
        assert "set-cookie" not in redirect.headers
