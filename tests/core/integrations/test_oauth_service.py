"""
Тесты OAuthService и IntegrationCredential.

Используются реальные PostgreSQL (shared БД через conftest) для repository,
и mock-storage + mock-HTTP для OAuthService.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx2
import pytest

from core.config.models import ServerConfig
from core.integrations.models import IntegrationCredential, IntegrationProvider
from core.integrations.oauth_service import OAuthService, OAuthTokenRefreshError
from core.integrations.providers.amocrm import parse_amocrm_subdomain_from_referer


class FakeHttpClient:
    """Фейковый HTTP-клиент, возвращает заданный ответ на POST."""

    def __init__(self, responses: list[httpx2.Response]) -> None:
        self._responses = list(responses)
        self._call_index = 0

    async def post(self, url: str, **kwargs: Any) -> httpx2.Response:
        if self._call_index >= len(self._responses):
            raise RuntimeError(f"FakeHttpClient: no response for call #{self._call_index}")
        resp = self._responses[self._call_index]
        self._call_index += 1
        return resp


@asynccontextmanager
async def _fake_http_factory(responses: list[httpx2.Response], **kwargs: Any):
    """Заменяет get_httpx_client: возвращает FakeHttpClient."""
    yield FakeHttpClient(responses)


_FAKE_REQUEST = httpx2.Request("POST", "https://oauth2.googleapis.com/token")


def _make_token_response(
    access_token: str = "new-access",
    refresh_token: str = "new-refresh",
    expires_in: int = 3600,
    *,
    status_code: int = 200,
    extra: dict[str, Any] | None = None,
) -> httpx2.Response:
    body: dict[str, Any] = {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_in": expires_in,
        "token_type": "Bearer",
        "scope": "https://www.googleapis.com/auth/documents",
    }
    if extra:
        body.update(extra)
    return httpx2.Response(status_code=status_code, json=body, request=_FAKE_REQUEST)


def _make_error_response(
    error: str,
    description: str = "",
    status_code: int = 400,
) -> httpx2.Response:
    return httpx2.Response(
        status_code=status_code,
        json={"error": error, "error_description": description},
        request=_FAKE_REQUEST,
    )


def _patch_auth_config(monkeypatch) -> None:
    """Подставляет OAuth-конфиг Google в настройки для тестов."""
    from core.config import get_settings
    from core.config.models import AuthConfig, AuthProviderConfig

    settings = get_settings()
    auth = AuthConfig(
        providers={
            "google": AuthProviderConfig(
                client_id="test-client-id",
                client_secret="test-secret",
                auth_url="https://accounts.google.com/o/oauth2/v2/auth",
                token_url="https://oauth2.googleapis.com/token",
            ),
        },
    )
    monkeypatch.setattr(settings, "auth", auth)


class FakeStorage:
    """Память с контрактом Redis set/get/getdel для OAuth state."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self._data.get(key)

    async def set(self, key: str, value: str, *, ttl: int) -> bool:
        if ttl <= 0:
            raise ValueError("ttl must be positive")
        self._data[key] = value
        return True

    async def getdel(self, key: str) -> str | None:
        return self._data.pop(key, None)


@pytest.fixture(autouse=True)
def credential_repository(app: object) -> None:
    _ = app
    from core.config import get_settings
    settings = get_settings()
    shared_url = settings.database.shared_url
    if shared_url is None:
        raise RuntimeError("DATABASE__SHARED_URL обязателен для тестов OAuth")


@pytest.fixture()
def fake_storage() -> FakeStorage:
    return FakeStorage()


@pytest.fixture()
def server_config() -> ServerConfig:
    return ServerConfig()


@pytest.fixture()
def oauth_service(app: object, fake_storage, server_config: ServerConfig) -> OAuthService:
    _ = app
    return OAuthService(redis=fake_storage, server_config=server_config)


class TestIntegrationCredential:
    @pytest.mark.asyncio
    async def test_upsert_and_get(self, unique_id: str) -> None:
        now = datetime.now(timezone.utc)
        cred = IntegrationCredential(
            credential_id=f"cred-{unique_id}",
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            access_token="access-123",
            refresh_token="refresh-456",
            expires_at=now + timedelta(hours=1),
            scope="https://www.googleapis.com/auth/documents",
            token_type="Bearer",
            metadata={"key": "value"},
            created_at=now,
            updated_at=now,
        )
        await IntegrationCredential.upsert_by_credential_id(cred)

        loaded = await IntegrationCredential.by_natural_key(
            company_id=cred.company_id,
            user_id=cred.user_id,
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            mailbox_binding_id=None,
        )
        assert loaded is not None
        assert loaded.credential_id == cred.credential_id
        assert loaded.access_token == "access-123"
        assert loaded.metadata == {"key": "value"}

        owned = await IntegrationCredential.find_for_user(
            company_id=cred.company_id,
            user_id=cred.user_id,
            credential_id=cred.credential_id,
        )
        assert owned is not None
        assert owned.credential_id == cred.credential_id
        assert await IntegrationCredential.find_for_user(
            company_id=cred.company_id,
            user_id=f"other-{unique_id}",
            credential_id=cred.credential_id,
        ) is None
        assert await IntegrationCredential.find_for_user(
            company_id=f"other-{unique_id}",
            user_id=cred.user_id,
            credential_id=cred.credential_id,
        ) is None
        with pytest.raises(ValueError, match="credential_id cannot be empty"):
            _ = await IntegrationCredential.find_for_user(
                company_id=cred.company_id,
                user_id=cred.user_id,
                credential_id="",
            )

    @pytest.mark.asyncio
    async def test_upsert_updates_existing(self, unique_id: str) -> None:
        now = datetime.now(timezone.utc)
        cred = IntegrationCredential(
            credential_id=f"cred-{unique_id}",
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="calendar",
            access_token="old-token",
            created_at=now,
            updated_at=now,
        )
        await IntegrationCredential.upsert_by_credential_id(cred)

        updated = cred.model_copy(update={
            "access_token": "new-token",
            "updated_at": datetime.now(timezone.utc),
        })
        await IntegrationCredential.upsert_by_credential_id(updated)

        loaded = await IntegrationCredential.by_natural_key(
            company_id=cred.company_id,
            user_id=cred.user_id,
            provider=IntegrationProvider.GOOGLE,
            service="calendar",
            mailbox_binding_id=None,
        )
        assert loaded is not None
        assert loaded.access_token == "new-token"
        assert loaded.credential_id == cred.credential_id

        clash = cred.model_copy(update={"credential_id": f"other-{unique_id}"})
        with pytest.raises(ValueError, match="already exists"):
            await IntegrationCredential.upsert_by_credential_id(clash)
        foreign = cred.model_copy(update={"company_id": f"other-{unique_id}"})
        with pytest.raises(ValueError, match="another company or user"):
            await IntegrationCredential.upsert_by_credential_id(foreign)
        with pytest.raises(ValueError, match="credential_id cannot be empty"):
            await IntegrationCredential.upsert_by_credential_id(
                cred.model_copy(update={"credential_id": ""})
            )

    @pytest.mark.asyncio
    async def test_list_by_user(self, unique_id: str) -> None:
        now = datetime.now(timezone.utc)
        company_id = f"company-{unique_id}"
        user_id = f"user-{unique_id}"

        for svc in ("calendar", "docs"):
            await IntegrationCredential.upsert_by_credential_id(IntegrationCredential(
                credential_id=f"cred-{unique_id}-{svc}",
                company_id=company_id,
                user_id=user_id,
                provider=IntegrationProvider.GOOGLE,
                service=svc,
                access_token=f"token-{svc}",
                created_at=now,
                updated_at=now,
            ))

        items = await IntegrationCredential.list_by_created_at_for_user_asc(company_id=company_id, user_id=user_id)
        assert len(items) == 2
        services = {c.service for c in items}
        assert services == {"calendar", "docs"}

    @pytest.mark.asyncio
    async def test_delete_by_user_provider_service(self, unique_id: str) -> None:
        now = datetime.now(timezone.utc)
        await IntegrationCredential.upsert_by_credential_id(IntegrationCredential(
            credential_id=f"cred-del-{unique_id}",
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            access_token="token",
            created_at=now,
            updated_at=now,
        ))

        deleted = await IntegrationCredential.delete_by_user_provider_service(
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
        )
        assert deleted is True

        loaded = await IntegrationCredential.by_natural_key(
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            mailbox_binding_id=None,
        )
        assert loaded is None
        with pytest.raises(ValueError, match="company_id cannot be empty"):
            _ = await IntegrationCredential.by_natural_key(
                company_id="",
                user_id=f"user-{unique_id}",
                provider=IntegrationProvider.GOOGLE,
                service="docs",
                mailbox_binding_id=None,
            )

    @pytest.mark.asyncio
    async def test_get_nonexistent_returns_none(self, unique_id: str) -> None:
        loaded = await IntegrationCredential.by_natural_key(
            company_id=f"nonexistent-{unique_id}",
            user_id=f"nonexistent-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            mailbox_binding_id=None,
        )
        assert loaded is None


class TestOAuthService:
    @pytest.mark.asyncio
    async def test_get_valid_token_returns_none_when_no_credential(
        self,
        oauth_service: OAuthService,
        unique_id: str,
    ) -> None:
        result = await oauth_service.get_valid_token(
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
        )
        assert result is None

    @pytest.mark.asyncio
    async def test_get_valid_token_returns_existing(
        self,
        oauth_service: OAuthService,
        unique_id: str,
    ) -> None:
        now = datetime.now(timezone.utc)
        cred = IntegrationCredential(
            credential_id=f"cred-valid-{unique_id}",
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            access_token="valid-token",
            expires_at=now + timedelta(hours=1),
            created_at=now,
            updated_at=now,
        )
        await IntegrationCredential.upsert_by_credential_id(cred)

        result = await oauth_service.get_valid_token(
            company_id=cred.company_id,
            user_id=cred.user_id,
            provider=IntegrationProvider.GOOGLE,
            service="docs",
        )
        assert result is not None
        assert result.access_token == "valid-token"

    @pytest.mark.asyncio
    async def test_build_auth_url_stores_state(
        self,
        oauth_service: OAuthService,
        fake_storage: FakeStorage,
        unique_id: str,
        monkeypatch,
    ) -> None:
        _patch_auth_config(monkeypatch)

        url = await oauth_service.build_auth_url(
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            scopes=["https://www.googleapis.com/auth/documents"],
            user_id=f"user-{unique_id}",
            company_id=f"company-{unique_id}",
            redirect_uri="http://localhost/callback",
        )

        assert "accounts.google.com" in url
        assert "test-client-id" in url

        stored_keys = [k for k in fake_storage._data if k.startswith("integration_oauth_state:")]
        assert len(stored_keys) == 1

        state_data = json.loads(fake_storage._data[stored_keys[0]])
        assert state_data["provider"] == "google"
        assert state_data["service"] == "docs"
        assert state_data["user_id"] == f"user-{unique_id}"

    @pytest.mark.asyncio
    async def test_build_auth_url_stores_oauth_ui_locale_peek_reads(
        self,
        oauth_service: OAuthService,
        fake_storage: FakeStorage,
        unique_id: str,
        monkeypatch,
    ) -> None:
        _patch_auth_config(monkeypatch)

        await oauth_service.build_auth_url(
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            scopes=["https://www.googleapis.com/auth/documents"],
            user_id=f"user-{unique_id}",
            company_id=f"company-{unique_id}",
            redirect_uri="http://localhost/callback",
            oauth_ui_locale="ru",
        )

        stored_keys = [k for k in fake_storage._data if k.startswith("integration_oauth_state:")]
        assert len(stored_keys) == 1
        state_data = json.loads(fake_storage._data[stored_keys[0]])
        assert state_data["oauth_ui_locale"] == "ru"
        state_token = stored_keys[0].split(":", 1)[1]
        peeked = await oauth_service.peek_oauth_state_ui_locale(state_token)
        assert peeked == "ru"
        assert await oauth_service.peek_oauth_state_ui_locale("missing-token") is None

    @pytest.mark.asyncio
    async def test_build_auth_url_default_redirect_uri_includes_service_path(
        self,
        oauth_service: OAuthService,
        fake_storage: FakeStorage,
        server_config: ServerConfig,
        unique_id: str,
        monkeypatch,
    ) -> None:
        """Callback смонтирован как /{server.name}/api/v1/integrations/... (см. core.app.factory)."""
        from urllib.parse import parse_qs, urlparse


        _patch_auth_config(monkeypatch)

        url = await oauth_service.build_auth_url(
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            scopes=["https://www.googleapis.com/auth/documents"],
            user_id=f"user-{unique_id}",
            company_id=f"company-{unique_id}",
        )

        redirect_uri = parse_qs(urlparse(url).query)["redirect_uri"][0]
        segment = server_config.name
        assert f"/{segment}/api/v1/integrations/oauth/callback" in redirect_uri

    @pytest.mark.asyncio
    async def test_is_expired(self) -> None:
        now = datetime.now(timezone.utc)
        expired = IntegrationCredential(
            credential_id="test",
            company_id="c",
            user_id="u",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            access_token="token",
            expires_at=now - timedelta(minutes=5),
            created_at=now,
            updated_at=now,
        )
        assert expired.is_expired() is True

        valid = expired.model_copy(update={"expires_at": now + timedelta(hours=1)})
        assert valid.is_expired() is False

        no_expiry = expired.model_copy(update={"expires_at": None})
        assert no_expiry.is_expired() is False

    @pytest.mark.asyncio
    async def test_complete_oauth_exchanges_code_and_saves_credential(
        self,
        oauth_service: OAuthService,
        fake_storage: FakeStorage,
        unique_id: str,
        monkeypatch,
    ) -> None:
        _patch_auth_config(monkeypatch)

        state_payload = {
            "provider": "google",
            "service": "docs",
            "user_id": f"user-{unique_id}",
            "company_id": f"company-{unique_id}",
            "redirect_uri": "http://localhost/callback",
            "return_path": "/chat",
            "scopes": "https://www.googleapis.com/auth/documents",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        state_token = f"state-{unique_id}"
        await fake_storage.set(
            key=f"integration_oauth_state:{state_token}",
            value=json.dumps(state_payload),
            ttl=600,
        )

        token_resp = _make_token_response(access_token="acc-123", refresh_token="ref-456")
        monkeypatch.setattr(
            "core.integrations.oauth_service.get_httpx_client",
            lambda **kw: _fake_http_factory([token_resp], **kw),
        )

        credential, return_path, flow_ctx, post_origin = await oauth_service.complete_oauth(
            state_token=state_token,
            code="auth-code-xyz",
        )

        assert credential.access_token == "acc-123"
        assert credential.refresh_token == "ref-456"
        assert credential.provider == IntegrationProvider.GOOGLE
        assert credential.service == "docs"
        assert return_path == "/chat"
        assert flow_ctx is None
        assert post_origin is None

        loaded = await IntegrationCredential.by_natural_key(
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            mailbox_binding_id=None,
        )
        assert loaded is not None
        assert loaded.access_token == "acc-123"

    @pytest.mark.asyncio
    async def test_complete_oauth_with_flow_context(
        self,
        oauth_service: OAuthService,
        fake_storage: FakeStorage,
        unique_id: str,
        monkeypatch,
    ) -> None:
        _patch_auth_config(monkeypatch)

        flow_ctx_input = {"flow_id": "f1", "session_id": "s1"}
        state_payload = {
            "provider": "google",
            "service": "docs",
            "user_id": f"user-{unique_id}",
            "company_id": f"company-{unique_id}",
            "redirect_uri": "http://localhost/callback",
            "return_path": "/",
            "scopes": "",
            "flow_context": flow_ctx_input,
        }
        state_token = f"state-fc-{unique_id}"
        await fake_storage.set(
            key=f"integration_oauth_state:{state_token}",
            value=json.dumps(state_payload),
            ttl=600,
        )

        token_resp = _make_token_response()
        monkeypatch.setattr(
            "core.integrations.oauth_service.get_httpx_client",
            lambda **kw: _fake_http_factory([token_resp], **kw),
        )

        _, _, flow_ctx_out, post_o = await oauth_service.complete_oauth(
            state_token=state_token, code="code",
        )
        assert flow_ctx_out == flow_ctx_input
        assert post_o is None

    @pytest.mark.asyncio
    async def test_complete_oauth_post_auth_redirect_origin(
        self,
        oauth_service: OAuthService,
        fake_storage: FakeStorage,
        unique_id: str,
        monkeypatch,
    ) -> None:
        from core.config import get_settings

        _patch_auth_config(monkeypatch)
        settings = get_settings()
        monkeypatch.setattr(settings.server, "platform_public_base_url", "http://lvh.me:8002")

        state_payload = {
            "provider": "google",
            "service": "docs",
            "user_id": f"user-{unique_id}",
            "company_id": f"company-{unique_id}",
            "redirect_uri": "http://localhost/callback",
            "return_path": "/networkle/namespaces/x/integrations",
            "scopes": "",
            "post_auth_redirect_origin": "http://system.lvh.me:8002",
        }
        state_token = f"state-po-{unique_id}"
        await fake_storage.set(
            key=f"integration_oauth_state:{state_token}",
            value=json.dumps(state_payload),
            ttl=600,
        )

        token_resp = _make_token_response()
        monkeypatch.setattr(
            "core.integrations.oauth_service.get_httpx_client",
            lambda **kw: _fake_http_factory([token_resp], **kw),
        )

        _, _, _, post_origin = await oauth_service.complete_oauth(
            state_token=state_token, code="code",
        )
        assert post_origin == "http://system.lvh.me:8002"

    @pytest.mark.asyncio
    async def test_complete_oauth_expired_state(
        self,
        oauth_service: OAuthService,
        fake_storage: FakeStorage,
        unique_id: str,
    ) -> None:
        with pytest.raises(ValueError, match="invalid or expired"):
            await oauth_service.complete_oauth(
                state_token=f"nonexistent-{unique_id}",
                code="code",
            )

    @pytest.mark.asyncio
    async def test_complete_oauth_missing_refresh_token(
        self,
        oauth_service: OAuthService,
        fake_storage: FakeStorage,
        unique_id: str,
        monkeypatch,
    ) -> None:
        _patch_auth_config(monkeypatch)

        state_payload = {
            "provider": "google",
            "service": "docs",
            "user_id": f"user-{unique_id}",
            "company_id": f"company-{unique_id}",
            "redirect_uri": "http://localhost/callback",
            "return_path": "/",
            "scopes": "",
        }
        state_token = f"state-noref-{unique_id}"
        await fake_storage.set(
            key=f"integration_oauth_state:{state_token}",
            value=json.dumps(state_payload),
            ttl=600,
        )

        no_refresh_resp = httpx2.Response(200, json={
            "access_token": "acc",
            "expires_in": 3600,
            "token_type": "Bearer",
        }, request=_FAKE_REQUEST)
        monkeypatch.setattr(
            "core.integrations.oauth_service.get_httpx_client",
            lambda **kw: _fake_http_factory([no_refresh_resp], **kw),
        )

        with pytest.raises(ValueError, match="missing refresh_token"):
            await oauth_service.complete_oauth(
                state_token=state_token, code="code",
            )

    @pytest.mark.asyncio
    async def test_refresh_token_success(
        self,
        oauth_service: OAuthService,
        unique_id: str,
        monkeypatch,
    ) -> None:
        _patch_auth_config(monkeypatch)

        now = datetime.now(timezone.utc)
        cred = IntegrationCredential(
            credential_id=f"cred-ref-{unique_id}",
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            access_token="old-access",
            refresh_token="refresh-valid",
            expires_at=now - timedelta(hours=1),
            created_at=now,
            updated_at=now,
        )
        await IntegrationCredential.upsert_by_credential_id(cred)

        token_resp = _make_token_response(access_token="refreshed-access")
        monkeypatch.setattr(
            "core.integrations.oauth_service.get_httpx_client",
            lambda **kw: _fake_http_factory([token_resp], **kw),
        )

        refreshed = await oauth_service.refresh_token(cred)
        assert refreshed.access_token == "refreshed-access"

        loaded = await IntegrationCredential.by_natural_key(
            company_id=cred.company_id,
            user_id=cred.user_id,
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            mailbox_binding_id=None,
        )
        assert loaded is not None
        assert loaded.access_token == "refreshed-access"

    @pytest.mark.asyncio
    async def test_refresh_token_invalid_grant_deletes_credential(
        self,
        oauth_service: OAuthService,
        unique_id: str,
        monkeypatch,
    ) -> None:
        _patch_auth_config(monkeypatch)

        now = datetime.now(timezone.utc)
        cred = IntegrationCredential(
            credential_id=f"cred-inv-{unique_id}",
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            access_token="old",
            refresh_token="revoked-refresh",
            expires_at=now - timedelta(hours=1),
            created_at=now,
            updated_at=now,
        )
        await IntegrationCredential.upsert_by_credential_id(cred)

        error_resp = _make_error_response("invalid_grant", "Token has been revoked")
        monkeypatch.setattr(
            "core.integrations.oauth_service.get_httpx_client",
            lambda **kw: _fake_http_factory([error_resp], **kw),
        )

        with pytest.raises(OAuthTokenRefreshError, match="invalid_grant"):
            await oauth_service.refresh_token(cred)

        loaded = await IntegrationCredential.by_natural_key(
            company_id=cred.company_id,
            user_id=cred.user_id,
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            mailbox_binding_id=None,
        )
        assert loaded is None

    @pytest.mark.asyncio
    async def test_refresh_token_missing_raises_and_deletes(
        self,
        oauth_service: OAuthService,
        unique_id: str,
    ) -> None:
        now = datetime.now(timezone.utc)
        cred = IntegrationCredential(
            credential_id=f"cred-noref-{unique_id}",
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            access_token="old",
            refresh_token=None,
            expires_at=now - timedelta(hours=1),
            created_at=now,
            updated_at=now,
        )
        await IntegrationCredential.upsert_by_credential_id(cred)

        with pytest.raises(OAuthTokenRefreshError, match="Missing refresh_token"):
            await oauth_service.refresh_token(cred)

        loaded = await IntegrationCredential.by_natural_key(
            company_id=cred.company_id,
            user_id=cred.user_id,
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            mailbox_binding_id=None,
        )
        assert loaded is None

    @pytest.mark.asyncio
    async def test_get_valid_token_auto_refreshes_expired(
        self,
        oauth_service: OAuthService,
        unique_id: str,
        monkeypatch,
    ) -> None:
        _patch_auth_config(monkeypatch)

        now = datetime.now(timezone.utc)
        cred = IntegrationCredential(
            credential_id=f"cred-exp-{unique_id}",
            company_id=f"company-{unique_id}",
            user_id=f"user-{unique_id}",
            provider=IntegrationProvider.GOOGLE,
            service="docs",
            access_token="expired-access",
            refresh_token="good-refresh",
            expires_at=now - timedelta(minutes=10),
            created_at=now,
            updated_at=now,
        )
        await IntegrationCredential.upsert_by_credential_id(cred)

        token_resp = _make_token_response(access_token="fresh-access", refresh_token="good-refresh")
        monkeypatch.setattr(
            "core.integrations.oauth_service.get_httpx_client",
            lambda **kw: _fake_http_factory([token_resp], **kw),
        )

        result = await oauth_service.get_valid_token(
            company_id=cred.company_id,
            user_id=cred.user_id,
            provider=IntegrationProvider.GOOGLE,
            service="docs",
        )
        assert result is not None
        assert result.access_token == "fresh-access"


class TestAmoRefererParse:
    def test_parse_subdomain_amocrm_ru(self) -> None:
        assert parse_amocrm_subdomain_from_referer("foo.amocrm.ru") == "foo"
        assert parse_amocrm_subdomain_from_referer("https://bar.amocrm.ru") == "bar"

    def test_parse_subdomain_kommo(self) -> None:
        assert parse_amocrm_subdomain_from_referer("https://acc.kommo.com") == "acc"

    def test_parse_none_empty(self) -> None:
        assert parse_amocrm_subdomain_from_referer(None) is None
        assert parse_amocrm_subdomain_from_referer("") is None
