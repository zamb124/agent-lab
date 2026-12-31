"""Доступность OAuth по сети и протоколы российских провайдеров входа."""

import hashlib
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx2 import ASGITransport, AsyncClient
from pydantic import ValidationError

from core.config import get_settings
from core.config.models import AuthConfig, GeoIpConfig
from core.identity.login_policy import foreign_login_allowed
from core.models.identity_models import AuthProvider, AuthSession, UserProviderRecord
from tests.fixtures.login_policy import regional_login
from tests.fixtures.phone_verification_emulator.app import create_phone_verification_emulator_app
from tests.fixtures.phone_verification_emulator.store import ProviderEmulatorStore

FOREIGN = {"google", "github", "apple"}
RU = {"X-Forwarded-For": "77.88.8.8"}
US = {"X-Forwarded-For": "8.8.8.8"}


def test_config_has_only_two_modes() -> None:
    assert AuthConfig().foreign_login_mode == "disabled"
    with pytest.raises(ValidationError):
        AuthConfig.model_validate({"foreign_login_mode": "enabled"})
    with pytest.raises(ValidationError):
        AuthConfig.model_validate({"trusted_proxy_networks": ["*"]})


@pytest.mark.parametrize("enabled", [False, True])
def test_unavailable_geoip_blocks_foreign_login(tmp_path, enabled):
    with regional_login(tmp_path):
        db = GeoIpConfig(enabled=enabled, db_path=str(tmp_path / "missing.csv.gz"))
        assert not foreign_login_allowed(
            get_settings().auth, db, peer_host="127.0.0.1", forwarded_for=["8.8.8.8"]
        )


@pytest.mark.asyncio
async def test_global_blocks_direct_login_and_lists(frontend_client, frontend_client_with_auth, flows_client):
    """Проверяем основной и соседний сервис и оба пути старта."""
    for client, base in [(frontend_client, "/frontend"), (flows_client, "/flows")]:
        result = await client.get(f"{base}/api/auth/providers", headers=US)
        assert result.status_code == 200
        assert result.headers["cache-control"] == "no-store"
        names = {p["name"] for p in result.json()["providers"]}
        assert "yandex" in names and not names.intersection(FOREIGN)
        for item in result.json()["providers"]:
            assert item["auth_url"] == f"{base}/api/auth/login/{item['name']}"
        for provider in FOREIGN:
            blocked = await client.get(f"{base}/api/auth/login/{provider}", headers=US)
            assert blocked.status_code == 403
            assert "auth_url" not in blocked.json()
            assert "set-cookie" not in blocked.headers
    status = await frontend_client_with_auth.get("/frontend/api/auth/status")
    assert status.status_code == 200
    assert status.headers["cache-control"] == "no-store"
    assert status.json()["total_providers"] == len(status.json()["available_providers"])
    assert not FOREIGN.intersection(status.json()["available_providers"])
    blocked = await frontend_client.get("/auth/login/github", headers=US)
    assert blocked.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(("peer", "forwarded", "allowed"), [
    ("77.88.8.8", ["8.8.8.8"], False),
    ("8.8.8.8", [], True),
    ("127.0.0.1", ["8.8.8.8, 77.88.8.8, 10.0.0.2"], False),
    ("127.0.0.1", ["8.8.8.8, 10.0.0.2"], True),
    ("127.0.0.1", ["2a02:6b8::1"], False),
    ("127.0.0.1", ["2001:4860:4860::8888"], True),
    ("127.0.0.1", ["::ffff:77.88.8.8"], False),
    ("127.0.0.1", ["8.8.8.8", "77.88.8.8"], False),
    ("127.0.0.1", ["8.8.8.8, invalid"], False),
    ("127.0.0.1", ["99.0.0.1"], False),
    ("127.0.0.1", ["192.168.1.1"], False),
    ("127.0.0.1", [], False),
])
async def test_regional_list_matches_start(frontend_app, tmp_path: Path, peer, forwarded, allowed):
    with regional_login(tmp_path):
        headers = [("X-Forwarded-For", value) for value in forwarded]
        async with AsyncClient(
            transport=ASGITransport(app=frontend_app, client=(peer, 1234)),
            base_url="https://linnex.io", headers=headers,
        ) as client:
            response = await client.get("/frontend/api/auth/providers")
            assert response.status_code == 200
            names = {p["name"] for p in response.json()["providers"]}
            assert "yandex" in names
            assert ("google" in names) is allowed
            result = await client.get("/frontend/api/auth/login/google")
            assert result.status_code == (200 if allowed else 403)
            assert result.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_callback_rechecks_country_mode_and_state(frontend_client, tmp_path, unique_id):
    """Ни смена сети, ни старый callback, ни подмена провайдера не дают получить сессию."""
    with regional_login(tmp_path):
        start = await frontend_client.get("/frontend/api/auth/login/apple", headers=US)
        state, = parse_qs(urlsplit(start.json()["auth_url"]).query)["state"]
        params = {"state": state, "code": unique_id}
        for attempt in [
            await frontend_client.get("/auth/callback/apple", params=params, headers=RU),
            await frontend_client.post("/auth/callback/apple", data=params, headers=RU),
            await frontend_client.get("/frontend/api/auth/callback", params=params, headers=RU),
        ]:
            assert attempt.status_code == 403
            assert "set-cookie" not in attempt.headers
        mismatch = await frontend_client.get(
            "/frontend/api/auth/callback", params={**params, "provider": "yandex"}, headers=RU
        )
        assert mismatch.status_code == 400
    blocked = await frontend_client.post("/auth/callback/apple", data=params, headers=US)
    assert blocked.status_code == 403


@pytest.mark.asyncio
async def test_mobile_login_rechecks_before_ticket_and_session(frontend_client, tmp_path, unique_id):
    verifier = "a" * 64
    with regional_login(tmp_path):
        start = await frontend_client.get("/frontend/api/auth/login/google", headers=US, params={
            "mobile_app": "io.linnex.app", "challenge": hashlib.sha256(verifier.encode()).hexdigest(),
        })
        state, = parse_qs(urlsplit(start.json()["auth_url"]).query)["state"]
        params = {"state": state, "code": unique_id}
        blocked = await frontend_client.get("/auth/callback/google", params=params, headers=RU, follow_redirects=False)
        assert blocked.status_code == 403 and "location" not in blocked.headers
        callback = await frontend_client.get("/auth/callback/google", params=params, headers=US, follow_redirects=False)
        assert callback.status_code == 303
        ticket, = parse_qs(urlsplit(callback.headers["location"]).query)["ticket"]
        result = await frontend_client.post(
            "/frontend/api/auth/login/mobile/complete", headers=RU, json={"ticket": ticket, "verifier": verifier}
        )
        assert result.status_code == 403
        assert "set-cookie" not in result.headers


@pytest.mark.asyncio
async def test_vk_login_isolated_from_same_yandex_id(frontend_client, frontend_di, emulator_server, unique_id):
    """Проверяем S256, device_id, повторный вход и изоляцию ID двух провайдеров."""
    store = ProviderEmulatorStore()
    store.seed_oauth("vk", phone="+79990000001", user_id=unique_id)
    store.allowed_scopes["vk"] = {"vkid.personal_info"}
    providers = get_settings().auth.providers
    original = providers["vk"]
    yandex_id = f"test_{unique_id}"
    existing = UserProviderRecord(
        user_provider_id=f"yandex:{unique_id}", user_id=yandex_id,
        provider_user_id=unique_id, provider_name=AuthProvider.YANDEX, email="existing@example.org",
    )
    await UserProviderRecord.set(existing)
    with emulator_server.serve(create_phone_verification_emulator_app(store)) as origin:
        providers["vk"] = original.model_copy(update={
            "client_id": "123456",
            "auth_url": origin + "/vk" + urlsplit(original.auth_url).path,
            "token_url": origin + "/vk" + urlsplit(original.token_url).path,
            "userinfo_url": origin + "/vk" + urlsplit(original.userinfo_url).path,
        })
        try:
            frontend_di.auth_service.reinitialize_providers()
            result = await frontend_client.get("/frontend/api/auth/providers")
            assert {p["name"] for p in result.json()["providers"]} == {"vk", "yandex"}
            users = set()
            verifier = "b" * 64
            for mobile in (False, True):
                params = {"return_path": "/join?c=abc"}
                if mobile:
                    params.update(mobile_app="io.linnex.app", challenge=hashlib.sha256(verifier.encode()).hexdigest())
                start = await frontend_client.get("/frontend/api/auth/login/vk", params=params)
                assert start.status_code == 200
                url = start.json()["auth_url"]
                query = parse_qs(urlsplit(url).query)
                assert "client_secret" not in query and "code_verifier" not in query
                assert query["redirect_uri"] == ["https://linnex.io/auth/callback/vk"]
                assert query["code_challenge_method"] == ["S256"]
                async with AsyncClient(trust_env=False) as browser:
                    redirect = await browser.get(url, follow_redirects=False)
                target = redirect.headers["location"]
                missing = await frontend_client.get(target.split("&device_id=")[0], follow_redirects=False)
                assert missing.status_code == 400
                response = await frontend_client.get(target, follow_redirects=False)
                assert response.status_code == 303, response.text
                if mobile:
                    assert "set-cookie" not in response.headers
                    ticket, = parse_qs(urlsplit(response.headers["location"]).query)["ticket"]
                    response = await frontend_client.post(
                        "/frontend/api/auth/login/mobile/complete", json={"ticket": ticket, "verifier": verifier}
                    )
                    assert response.status_code == 200
                    assert response.json() == {"redirect_url": "https://linnex.io/join?c=abc"}
                else:
                    assert response.headers["location"] == "https://linnex.io/join?c=abc"
                session = await AuthSession.get(response.cookies["session_id"])
                assert session is not None and session.provider == AuthProvider.VK
                assert session.access_token is None and session.refresh_token is None
                users.add(session.user_id)
                assert (await frontend_client.get(target, follow_redirects=False)).status_code == 400
            binding = await UserProviderRecord.by_provider_and_provider_user_id(AuthProvider.VK, unique_id)
            assert binding is not None and users == {binding.user_id} and binding.user_id != yandex_id
            assert binding.metadata == {} and binding.email == ""
            assert len(store.token_requests["vk"]) == 2
            assert len(store.access_tokens) == 2
            assert all(len(token) > 255 for token in store.access_tokens)
        finally:
            providers["vk"] = original
            frontend_di.auth_service.reinitialize_providers()
