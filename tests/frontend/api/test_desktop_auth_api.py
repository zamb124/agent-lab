"""Integration тесты desktop auth: PKCE-handoff, одноразовость, выпуск hum_ ключа. Без моков."""

import base64
import hashlib
import secrets

import pytest
from httpx2 import AsyncClient


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


@pytest.mark.asyncio
class TestDesktopAuthApi:
    async def test_full_pkce_roundtrip_issues_hum_key(
        self, frontend_client: AsyncClient, auth_headers
    ):
        verifier, challenge = _pkce_pair()
        state = secrets.token_urlsafe(24)

        approved = await frontend_client.post(
            "/frontend/api/desktop-auth/approve",
            headers=auth_headers,
            json={"handoff_state": state, "code_challenge": challenge, "device_name": "pytest-mac"},
        )
        assert approved.status_code == 200, approved.text
        body = approved.json()
        assert body["handoff_code"]
        assert body["redirect_url"].startswith("linnex://auth/callback")
        assert body["expires_in_seconds"] == 60

        exchanged = await frontend_client.post(
            "/frontend/api/desktop-auth/exchange",
            json={"handoff_code": body["handoff_code"], "code_verifier": verifier},
        )
        assert exchanged.status_code == 200, exchanged.text
        key_body = exchanged.json()
        assert key_body["api_key"].startswith("hum_")
        assert key_body["company_id"]
        assert key_body["user_id"]

    async def test_exchange_is_one_time(self, frontend_client: AsyncClient, auth_headers):
        verifier, challenge = _pkce_pair()
        state = secrets.token_urlsafe(24)
        approved = await frontend_client.post(
            "/frontend/api/desktop-auth/approve",
            headers=auth_headers,
            json={"handoff_state": state, "code_challenge": challenge, "device_name": ""},
        )
        code = approved.json()["handoff_code"]

        first = await frontend_client.post(
            "/frontend/api/desktop-auth/exchange",
            json={"handoff_code": code, "code_verifier": verifier},
        )
        assert first.status_code == 200

        second = await frontend_client.post(
            "/frontend/api/desktop-auth/exchange",
            json={"handoff_code": code, "code_verifier": verifier},
        )
        assert second.status_code in (401, 403, 404, 410), second.text

    async def test_exchange_rejects_wrong_verifier(self, frontend_client: AsyncClient, auth_headers):
        _verifier, challenge = _pkce_pair()
        wrong_verifier, _other = _pkce_pair()
        state = secrets.token_urlsafe(24)
        approved = await frontend_client.post(
            "/frontend/api/desktop-auth/approve",
            headers=auth_headers,
            json={"handoff_state": state, "code_challenge": challenge, "device_name": ""},
        )
        code = approved.json()["handoff_code"]

        exchanged = await frontend_client.post(
            "/frontend/api/desktop-auth/exchange",
            json={"handoff_code": code, "code_verifier": wrong_verifier},
        )
        assert exchanged.status_code in (401, 403), exchanged.text

    async def test_exchange_rejects_unknown_code(self, frontend_client: AsyncClient):
        verifier, _ = _pkce_pair()
        exchanged = await frontend_client.post(
            "/frontend/api/desktop-auth/exchange",
            json={"handoff_code": secrets.token_urlsafe(32), "code_verifier": verifier},
        )
        assert exchanged.status_code in (401, 403, 404), exchanged.text

    async def test_approve_requires_auth(self, frontend_client: AsyncClient):
        _verifier, challenge = _pkce_pair()
        approved = await frontend_client.post(
            "/frontend/api/desktop-auth/approve",
            json={"handoff_state": secrets.token_urlsafe(24), "code_challenge": challenge, "device_name": ""},
        )
        assert approved.status_code == 401

    async def test_approve_with_callback_port_redirects_to_loopback(
        self, frontend_client: AsyncClient, auth_headers
    ):
        """Terminal login headless CLI: redirect идёт на loopback вместо deep-link."""
        _verifier, challenge = _pkce_pair()
        state = secrets.token_urlsafe(24)
        approved = await frontend_client.post(
            "/frontend/api/desktop-auth/approve",
            headers=auth_headers,
            json={
                "handoff_state": state,
                "code_challenge": challenge,
                "device_name": "pytest-cli",
                "callback_port": 18432,
            },
        )
        assert approved.status_code == 200, approved.text
        body = approved.json()
        assert body["redirect_url"].startswith("http://127.0.0.1:18432/auth/callback"), body["redirect_url"]
        assert f"state={state}" in body["redirect_url"]
        assert "linnex://" not in body["redirect_url"]

    async def test_approve_rejects_invalid_callback_port(self, frontend_client: AsyncClient, auth_headers):
        _verifier, challenge = _pkce_pair()
        approved = await frontend_client.post(
            "/frontend/api/desktop-auth/approve",
            headers=auth_headers,
            json={
                "handoff_state": secrets.token_urlsafe(24),
                "code_challenge": challenge,
                "device_name": "",
                "callback_port": 0,
            },
        )
        assert approved.status_code in (400, 422)

    async def test_approve_validates_challenge_shape(self, frontend_client: AsyncClient, auth_headers):
        approved = await frontend_client.post(
            "/frontend/api/desktop-auth/approve",
            headers=auth_headers,
            json={"handoff_state": secrets.token_urlsafe(24), "code_challenge": "short", "device_name": ""},
        )
        assert approved.status_code in (400, 422)
