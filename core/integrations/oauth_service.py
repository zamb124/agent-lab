"""
Единый OAuth2 flow: start, complete, refresh, get_valid_token.

Заменяет дублированную OAuth-логику в CalendarService и используется
тулами Google Docs, Calendar и любыми будущими интеграциями.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from uuid import uuid4

from core.clients.redis_client import RedisClient, RedisOperationError
from core.config import get_settings
from core.config.models import ServerConfig
from core.http.client import get_httpx_client
from core.integrations.guided_integration_error import OAuthErrorLocale
from core.integrations.models import (
    IntegrationCredential,
    IntegrationProvider,
    OAuthProviderConfig,
)
from core.integrations.providers.amocrm import (
    build_amocrm_auth_query,
    interpolate_subdomain_in_url,
    parse_amocrm_subdomain_from_referer,
)
from core.logging import get_logger
from core.platform_brand.resolver import resolve_oauth_brand_origin
from core.types import JsonObject, parse_json_object, require_json_object
from core.utils.domain import is_allowed_integration_return_origin

logger = get_logger(__name__)

OAUTH_STATE_TTL = 600
OAUTH_STATE_PREFIX = "integration_oauth_state"
TOKEN_EXPIRY_BUFFER = timedelta(minutes=2)

CredentialSavedHook = Callable[[IntegrationCredential], Awaitable[None]]

_oauth_credential_saved_hook: CredentialSavedHook | None = None


def set_oauth_credential_saved_hook(hook: CredentialSavedHook) -> None:
    """
    Опциональный async-callback после успешного upsert credential в complete_oauth.
    Сервисы (например CRM) диспатчат сохранение в реестр интеграций.
    """
    global _oauth_credential_saved_hook
    _oauth_credential_saved_hook = hook


class OAuthTokenRefreshError(Exception):
    """Refresh token отозван или невалиден, credential удалён из БД."""


class OAuthService:
    """
    Универсальный OAuth2 сервис для внешних интеграций.

    Тулы и сервисы вызывают его методы ЯВНО:
    - build_auth_url() — получить URL для авторизации пользователя
    - complete_oauth() — обменять code на токены после callback
    - get_valid_token() — получить credential из БД с auto-refresh
    - refresh_token() — принудительный refresh
    """

    def __init__(self, redis: RedisClient, server_config: ServerConfig) -> None:
        self._redis: RedisClient = redis
        # ServerConfig через DI, не global get_settings(): в service_processes
        # одного pytest-процесса кэш-синглтон get_settings() принадлежит первому
        # поднявшемуся сервису — имя сегмента callback чужое остальным.
        self._server_config: ServerConfig = server_config

    def get_provider_config(
        self,
        provider: IntegrationProvider | str,
        *,
        amocrm_subdomain: str | None = None,
    ) -> OAuthProviderConfig:
        settings = get_settings()
        provider_key = provider.value if isinstance(provider, IntegrationProvider) else str(provider)
        p_enum: IntegrationProvider = (
            provider if isinstance(provider, IntegrationProvider) else IntegrationProvider(provider_key)
        )
        auth_provider = settings.auth.providers.get(provider_key)
        if auth_provider is None or not auth_provider.enabled:
            raise ValueError(f"OAuth provider '{provider_key}' is disabled or not configured")
        if not auth_provider.client_id:
            raise ValueError(f"OAuth provider '{provider_key}': client_id is required")
        if not auth_provider.client_secret:
            raise ValueError(f"OAuth provider '{provider_key}': client_secret is required")
        if not auth_provider.auth_url:
            raise ValueError(f"OAuth provider '{provider_key}': auth_url is required")
        if not auth_provider.token_url:
            raise ValueError(f"OAuth provider '{provider_key}': token_url is required")

        auth_url = auth_provider.auth_url
        token_url = auth_provider.token_url
        if "{subdomain}" in auth_url or "{subdomain}" in token_url:
            if not amocrm_subdomain or not str(amocrm_subdomain).strip():
                raise ValueError('OAuth amocrm: amocrm_subdomain is required (amo account subdomain).')
            auth_url = interpolate_subdomain_in_url(auth_url, str(amocrm_subdomain))
            token_url = interpolate_subdomain_in_url(token_url, str(amocrm_subdomain))

        return OAuthProviderConfig(
            provider=p_enum,
            client_id=auth_provider.client_id,
            client_secret=auth_provider.client_secret,
            auth_url=auth_url,
            token_url=token_url,
            token_request_format=auth_provider.token_request_format,
        )

    async def build_auth_url(
        self,
        *,
        provider: IntegrationProvider,
        service: str,
        scopes: list[str],
        user_id: str,
        company_id: str,
        redirect_uri: str | None = None,
        return_path: str = "/",
        flow_context: JsonObject | None = None,
        amocrm_subdomain: str | None = None,
        return_origin: str | None = None,
        oauth_ui_locale: OAuthErrorLocale | None = None,
        brand_host: str | None = None,
    ) -> str:
        """
        Генерирует OAuth authorization URL.

        State сохраняется в PostgreSQL Storage (ключ integration_oauth_state:, TTL 600s).
        Если redirect_uri не указан, используется дефолтный callback интеграций.

        amocrm_subdomain: поддомен amo (без .amocrm.ru) — обязателен для provider amocrm.

        return_origin: фактический origin вкладки (например http://system.lvh.me:8002) для редиректа
        после успешного OAuth; должен принадлежать одному из platform brand apex или dev-кластеру.

        brand_host: Host header вкладки (или apex) для redirect_uri, если redirect_uri не задан явно.

        oauth_ui_locale: локаль SPA при старте OAuth (ru/en), сохраняется в state для страницы ошибки
        callback после редиректа с провайдера (куки браузера на callback могут не совпасть с вкладкой приложения).

        flow_context (если передан) содержит идентификаторы flow-сессии
        (flow_id, session_id, task_id, context_id, branch_id, channel, context_data)
        для auto-resume после OAuth callback.
        """
        if not return_path.startswith("/") or return_path.startswith("//"):
            raise ValueError("return_path must start with single '/'")

        oauth_config = self.get_provider_config(
            provider,
            amocrm_subdomain=amocrm_subdomain,
        )

        if redirect_uri is None:
            origin = resolve_oauth_brand_origin(
                brand_host=brand_host,
                return_origin=return_origin,
            )
            public_segment = self._server_config.name
            redirect_uri = f"{origin}/{public_segment}/api/v1/integrations/oauth/callback"

        state_token = secrets.token_urlsafe(32)
        state_key = f"{OAUTH_STATE_PREFIX}:{state_token}"
        state_payload: JsonObject = {
            "provider": provider.value,
            "service": service,
            "user_id": user_id,
            "company_id": company_id,
            "redirect_uri": redirect_uri,
            "return_path": return_path,
            "scopes": " ".join(scopes),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        if amocrm_subdomain is not None and str(amocrm_subdomain).strip() != "":
            state_payload["amocrm_subdomain"] = str(amocrm_subdomain).strip()
        if return_origin is not None and str(return_origin).strip():
            ro = str(return_origin).strip().rstrip("/")
            settings = get_settings()
            pub_ref = settings.server.platform_public_base_url
            if pub_ref is None or not str(pub_ref).strip():
                pub_ref = resolve_oauth_brand_origin(
                    brand_host=brand_host,
                    return_origin=return_origin,
                )
            if not is_allowed_integration_return_origin(ro, pub_ref):
                raise ValueError(
                    'return_origin is not an allowed platform brand apex or dev cluster'
                )
            state_payload["post_auth_redirect_origin"] = ro
        if oauth_ui_locale == "ru" or oauth_ui_locale == "en":
            state_payload["oauth_ui_locale"] = oauth_ui_locale
        if flow_context is not None:
            state_payload["flow_context"] = flow_context
        stored = await self._redis.set(
            state_key,
            json.dumps(state_payload),
            ttl=OAUTH_STATE_TTL,
        )
        if not stored:
            raise RedisOperationError(f"oauth state was not stored: {state_key}")
        if oauth_config.provider == IntegrationProvider.AMOCRM:
            query = build_amocrm_auth_query(
                client_id=oauth_config.client_id,
                state_token=state_token,
            )
        else:
            query = urlencode(
                {
                    "client_id": oauth_config.client_id,
                    "redirect_uri": redirect_uri,
                    "response_type": "code",
                    "scope": " ".join(scopes),
                    "state": state_token,
                    "access_type": "offline",
                    "prompt": "consent",
                    "include_granted_scopes": "true",
                }
            )
        logger.info(
            "integrations.oauth.auth.url.built.provider",
            provider=provider.value,
            service=service,
            user=user_id,
            company=company_id,
        )
        return f"{oauth_config.auth_url}?{query}"

    async def peek_oauth_state_ui_locale(self, state_token: str) -> OAuthErrorLocale | None:
        """
        Читает oauth_ui_locale из state до complete_oauth (state затем удаляется).

        Нужен для HTML ошибок callback: после редиректа с внешнего OAuth-провайдера cookie language
        на приложении часто не совпадает с локалью вкладки при старте authorize.
        """
        if not state_token.strip():
            return None
        state_key = f"{OAUTH_STATE_PREFIX}:{state_token.strip()}"
        raw_state = await self._redis.get(state_key)
        if raw_state is None:
            return None
        payload = parse_json_object(raw_state, "oauth.state.peek")
        loc = payload.get("oauth_ui_locale")
        if loc == "ru":
            return "ru"
        if loc == "en":
            return "en"
        return None

    async def complete_oauth(
        self,
        *,
        state_token: str,
        code: str,
        referer: str | None = None,
    ) -> tuple[IntegrationCredential, str, JsonObject | None, str | None]:
        """
        Обменивает authorization code на токены и сохраняет credential.

        Возвращает:
            (credential, return_path, flow_context, post_auth_redirect_origin)
            flow_context — None если OAuth инициирован без привязки к flow.
            post_auth_redirect_origin — origin для финального редиректа или None.
        """
        state_key = f"{OAUTH_STATE_PREFIX}:{state_token}"
        raw_state = await self._redis.getdel(state_key)
        if raw_state is None:
            raise ValueError("OAuth state is invalid or expired")

        state_payload = parse_json_object(raw_state, "oauth.state")

        provider_str = state_payload.get("provider")
        if not isinstance(provider_str, str) or provider_str == "":
            raise ValueError("OAuth state provider is required")
        provider = IntegrationProvider(provider_str)

        service = state_payload.get("service")
        if not isinstance(service, str) or service == "":
            raise ValueError("OAuth state service is required")
        user_id = state_payload.get("user_id")
        if not isinstance(user_id, str) or user_id == "":
            raise ValueError("OAuth state user_id is required")
        company_id = state_payload.get("company_id")
        if not isinstance(company_id, str) or company_id == "":
            raise ValueError("OAuth state company_id is required")
        redirect_uri = state_payload.get("redirect_uri")
        if not isinstance(redirect_uri, str) or redirect_uri == "":
            raise ValueError("OAuth state redirect_uri is required")
        return_path = state_payload.get("return_path")
        if not isinstance(return_path, str) or not return_path.startswith("/") or return_path.startswith("//"):
            raise ValueError("OAuth state return_path is invalid")
        scopes_raw = state_payload.get("scopes", "")
        scopes = scopes_raw if isinstance(scopes_raw, str) else ""
        flow_context_raw = state_payload.get("flow_context")
        flow_context = (
            require_json_object(flow_context_raw, "oauth.state.flow_context")
            if flow_context_raw is not None
            else None
        )

        amocrm_subdomain_raw = state_payload.get("amocrm_subdomain")
        amocrm_subdomain: str | None = (
            str(amocrm_subdomain_raw).strip()
            if isinstance(amocrm_subdomain_raw, str) and amocrm_subdomain_raw.strip()
            else None
        )
        if provider == IntegrationProvider.AMOCRM and amocrm_subdomain is None:
            ref_sub = parse_amocrm_subdomain_from_referer(referer)
            if ref_sub is not None:
                amocrm_subdomain = ref_sub

        oauth_config = self.get_provider_config(
            provider,
            amocrm_subdomain=amocrm_subdomain,
        )
        async with get_httpx_client(timeout=30.0) as client:
            if oauth_config.token_request_format == "json":
                token_response = await client.post(
                    oauth_config.token_url,
                    json={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": redirect_uri,
                        "client_id": oauth_config.client_id,
                        "client_secret": oauth_config.client_secret,
                    },
                    headers={"Content-Type": "application/json"},
                )
            else:
                token_response = await client.post(
                    oauth_config.token_url,
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": redirect_uri,
                        "client_id": oauth_config.client_id,
                        "client_secret": oauth_config.client_secret,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
            if token_response.status_code >= 400:
                logger.error(
                    "integrations.oauth.token.exchange.failed.provider",
                    provider=provider_str,
                    service=service,
                    status=token_response.status_code,
                    body=token_response.text[:500],
                )
            _ = token_response.raise_for_status()
            token_payload = parse_json_object(token_response.content, "oauth.token.response")

        access_token = token_payload.get("access_token")
        if not isinstance(access_token, str) or access_token == "":
            raise ValueError("OAuth response missing access_token")
        refresh_token = token_payload.get("refresh_token")
        if not isinstance(refresh_token, str) or refresh_token == "":
            raise ValueError("OAuth response missing refresh_token")

        expires_at = None
        expires_in = token_payload.get("expires_in")
        if isinstance(expires_in, int) and expires_in > 0:
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

        scope = token_payload.get("scope")
        token_type = token_payload.get("token_type")

        now = datetime.now(timezone.utc)
        metadata: JsonObject = {}
        if provider == IntegrationProvider.AMOCRM:
            if not amocrm_subdomain:
                raise ValueError('OAuth amocrm: state is missing amocrm_subdomain')
            metadata["amocrm_subdomain"] = amocrm_subdomain

        credential = IntegrationCredential(
            credential_id=uuid4().hex,
            company_id=company_id,
            user_id=user_id,
            provider=provider,
            service=service,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
            scope=scope if isinstance(scope, str) else scopes if scopes else None,
            token_type=token_type if isinstance(token_type, str) else "Bearer",
            metadata=metadata,
            created_at=now,
            updated_at=now,
        )

        existing = await IntegrationCredential.by_natural_key(
            company_id=company_id,
            user_id=user_id,
            provider=provider,
            service=service,
            mailbox_binding_id=None,
        )
        if existing:
            merged_meta = {**existing.metadata, **metadata}
            credential = credential.model_copy(
                update={
                    "credential_id": existing.credential_id,
                    "metadata": merged_meta,
                    "created_at": existing.created_at,
                }
            )

        await IntegrationCredential.upsert_by_credential_id(credential)
        logger.info(
            "integrations.oauth.credential.saved.provider.service",
            provider=provider.value,
            service=service,
            user=user_id,
            company=company_id,
        )
        if _oauth_credential_saved_hook is not None:
            await _oauth_credential_saved_hook(credential)

        post_auth_redirect_origin: str | None = None
        post_raw = state_payload.get("post_auth_redirect_origin")
        if isinstance(post_raw, str) and post_raw.strip():
            ro = post_raw.strip().rstrip("/")
            settings = get_settings()
            pub_ref = settings.server.platform_public_base_url
            if is_allowed_integration_return_origin(ro, pub_ref):
                post_auth_redirect_origin = ro

        return credential, return_path, flow_context, post_auth_redirect_origin

    async def refresh_token(
        self,
        credential: IntegrationCredential,
    ) -> IntegrationCredential:
        """
        Обновляет access_token через refresh_token.

        При invalid_grant удаляет credential и бросает OAuthTokenRefreshError.
        """
        if not credential.refresh_token:
            logger.warning(
                "integrations.oauth.refresh.impossible.refresh_token.deleting",
                provider=credential.provider,
                service=credential.service,
                user=credential.user_id,
            )
            _ = await IntegrationCredential.delete_by_user_provider_service(
                company_id=credential.company_id,
                user_id=credential.user_id,
                provider=credential.provider,
                service=credential.service,
            )
            raise OAuthTokenRefreshError(
                f"Missing refresh_token: provider={credential.provider}, "
                + f"service={credential.service}, user={credential.user_id}"
            )

        amocrm_sub: str | None = None
        if credential.provider == IntegrationProvider.AMOCRM:
            sub_raw = credential.metadata.get("amocrm_subdomain")
            if not isinstance(sub_raw, str) or not sub_raw.strip():
                raise RuntimeError('amocrm: credential.metadata has no amocrm_subdomain')
            amocrm_sub = sub_raw.strip()

        oauth_config = self.get_provider_config(
            credential.provider,
            amocrm_subdomain=amocrm_sub,
        )
        async with get_httpx_client(timeout=30.0) as client:
            if oauth_config.token_request_format == "json":
                response = await client.post(
                    oauth_config.token_url,
                    json={
                        "grant_type": "refresh_token",
                        "refresh_token": credential.refresh_token,
                        "client_id": oauth_config.client_id,
                        "client_secret": oauth_config.client_secret,
                    },
                    headers={"Content-Type": "application/json"},
                )
            else:
                response = await client.post(
                    oauth_config.token_url,
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": credential.refresh_token,
                        "client_id": oauth_config.client_id,
                        "client_secret": oauth_config.client_secret,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )

        if response.status_code >= 400:
            payload: JsonObject = {}
            if response.content.lstrip().startswith(b"{"):
                payload = parse_json_object(response.content, "oauth.refresh.error")
            oauth_error = payload.get("error")
            oauth_error_desc = payload.get("error_description")

            if oauth_error == "invalid_grant":
                logger.warning(
                    "integrations.oauth.refresh.invalid_grant.deleting.credential",
                    provider=credential.provider,
                    service=credential.service,
                    user=credential.user_id,
                    desc=oauth_error_desc,
                )
                _ = await IntegrationCredential.delete_by_user_provider_service(
                    company_id=credential.company_id,
                    user_id=credential.user_id,
                    provider=credential.provider,
                    service=credential.service,
                )
                reason = f"invalid_grant:{oauth_error_desc}" if oauth_error_desc else "invalid_grant"
                raise OAuthTokenRefreshError(
                    f"Token refresh revoked: provider={credential.provider}, "
                    + f"service={credential.service}, user={credential.user_id}, reason={reason}"
                )
            raise RuntimeError(
                f"Token refresh failed: provider={credential.provider}, "
                + f"service={credential.service}, status={response.status_code}, "
                + f"error={oauth_error}, description={oauth_error_desc}"
            )

        token_payload = parse_json_object(response.content, "oauth.refresh.response")
        access_token = token_payload.get("access_token")
        if not isinstance(access_token, str) or access_token == "":
            raise ValueError("Token refresh response missing access_token")

        expires_at = None
        expires_in = token_payload.get("expires_in")
        if isinstance(expires_in, int) and expires_in > 0:
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

        next_refresh_token = token_payload.get("refresh_token")
        if not isinstance(next_refresh_token, str) or next_refresh_token == "":
            next_refresh_token = credential.refresh_token

        token_type = token_payload.get("token_type")
        scope = token_payload.get("scope")

        refreshed = credential.model_copy(
            update={
                "access_token": access_token,
                "refresh_token": next_refresh_token,
                "expires_at": expires_at,
                "token_type": token_type if isinstance(token_type, str) else credential.token_type,
                "scope": scope if isinstance(scope, str) else credential.scope,
                "updated_at": datetime.now(timezone.utc),
            }
        )
        await IntegrationCredential.upsert_by_credential_id(refreshed)
        return refreshed

    async def get_valid_token(
        self,
        *,
        company_id: str,
        user_id: str,
        provider: IntegrationProvider,
        service: str,
    ) -> IntegrationCredential | None:
        """
        Получает credential из БД. Если expired — auto-refresh.

        Возвращает:
            IntegrationCredential с актуальным access_token или None если нет записи.

        Исключения:
            OAuthTokenRefreshError: при отозванном refresh_token (credential удалён).
        """
        credential = await IntegrationCredential.by_natural_key(
            company_id=company_id,
            user_id=user_id,
            provider=provider,
            service=service,
            mailbox_binding_id=None,
        )
        if credential is None:
            return None

        if credential.is_expired() or self._is_about_to_expire(credential):
            credential = await self.refresh_token(credential)
            logger.info(
                "integrations.oauth.token.auto.refreshed.provider",
                provider=provider,
                service=service,
                user=user_id,
            )

        return credential

    @staticmethod
    def _is_about_to_expire(credential: IntegrationCredential) -> bool:
        if credential.expires_at is None:
            return False
        expires_at = credential.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at <= datetime.now(timezone.utc) + TOKEN_EXPIRY_BUFFER
