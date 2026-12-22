"""
Определение компании из запроса.
"""


import re
import time
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from core.config import settings
from core.identity.membership_revocation import get_membership_revocation_registry
from core.logging import get_logger
from core.models.identity_models import Company, User
from core.utils.domain import extract_company_subdomain, extract_subdomain, is_supported_domain
from core.utils.tokens import TokenData, TokenType

from .route_config import RouteContextType

logger = get_logger(__name__)
# POST принятия инвайта: пользователь намеренно ещё не в members этой компании
_INVITE_ACCEPT_PATHS = frozenset({
    "/api/invites/accept",
    "/frontend/api/invites/accept",
})

# GET идентичности вошедшего: ответ содержит только данные самого пользователя
# и его session company — данных host-компании в нём нет. Без этого исключения
# вошедший пользователь чужой компании не может даже открыть /join: проба
# auth/me падает 403 до рендера карточки приглашения.
_IDENTITY_READ_PATHS = frozenset({
    "/api/auth/me",
    "/frontend/api/auth/me",
})

# Кэшируются только сведения о компании и поддомене.
_COMPANY_RESOLVER_CACHE_TTL_SECONDS = 30


class _TtlCache[K, V]:
    """
    Process-local TTL-кэш ``K -> V`` для горячих lookup CompanyResolver.

    Намеренно простой: без LRU eviction (auth-горячая память невелика — число
    активных поддоменов и компаний на одном узле
    ограничено). `time.monotonic` устойчив к перескокам wall clock.
    """

    def __init__(self, *, ttl_seconds: int) -> None:
        self._ttl_seconds: int = ttl_seconds
        self._items: dict[K, tuple[float, V]] = {}

    def get(self, key: K) -> V | None:
        record = self._items.get(key)
        if record is None:
            return None
        expires_at, value = record
        if expires_at <= time.monotonic():
            del self._items[key]
            return None
        return value

    def set(self, key: K, value: V) -> None:
        self._items[key] = (time.monotonic() + self._ttl_seconds, value)


class CompanyResolver:
    """Определяет компанию из запроса"""

    def __init__(self) -> None:
        self._subdomain_to_company_id_cache: _TtlCache[str, str | None] = _TtlCache(
            ttl_seconds=_COMPANY_RESOLVER_CACHE_TTL_SECONDS
        )
        self._company_cache: _TtlCache[str, Company | None] = _TtlCache(
            ttl_seconds=_COMPANY_RESOLVER_CACHE_TTL_SECONDS
        )

    async def _cached_subdomain_to_company_id(self, subdomain: str) -> str | None:
        cached = self._subdomain_to_company_id_cache.get(subdomain)
        if cached is not None:
            return cached or None
        company = await Company.by_subdomain(subdomain)
        company_id = None if company is None else company.company_id
        if company is not None:
            self._company_cache.set(company.company_id, company)
        self._subdomain_to_company_id_cache.set(subdomain, company_id or "")
        return company_id

    async def _cached_company(self, company_id: str) -> Company | None:
        cached = self._company_cache.get(company_id)
        if cached is not None:
            return cached
        company = await Company.get(company_id)
        self._company_cache.set(company_id, company)
        return company

    @staticmethod
    async def has_current_membership(user: User, company_id: str) -> bool:
        """Пользователь прочитан при аутентификации. Отзыв мог произойти после чтения."""
        return company_id in user.companies and not await get_membership_revocation_registry().is_revoked(
            user.user_id, company_id
        )

    async def resolve(
        self,
        request: Request,
        token_data: TokenData | None = None,
        context_type: RouteContextType = "frontend",
        *,
        user: User | None = None,
    ) -> Company | None:
        """
        Субдомен определяет компанию пользовательской сессии с проверкой членства.
        Встроенный сценарий всегда принадлежит компании из его подписанной сессии.

        Публичные anonymous-роуты: компания с субдомена по возможности, без membership.
        """
        if context_type == "anonymous":
            return await self._resolve_anonymous(request)
        if token_data and (not token_data.user_id or user is None or user.user_id != token_data.user_id):
            raise HTTPException(status_code=403, detail="Missing or mismatched user identity")
        if token_data and token_data.token_type == TokenType.EMBED_SESSION:
            # The host belongs to the page displaying the widget. Only the
            # signed embed session identifies its execution tenant.
            company_id = token_data.company_id
            override = request.headers.get("X-Company-Id")
            if not company_id or (override and override != company_id):
                raise HTTPException(status_code=403, detail="Invalid embed company")
            await self._assert_company_membership(request, company_id, user)
            company = await self._cached_company(company_id)
            if company is None:
                raise HTTPException(status_code=403, detail="Invalid embed company")
            return company
        return await self._resolve_company_from_host(request, token_data, context_type, user)

    async def _resolve_anonymous(self, request: Request) -> Company | None:
        host = request.headers.get("host", "")

        override_company_id = request.headers.get("X-Company-Id")
        if override_company_id:
            if settings.server.env != "production":
                company = await self._cached_company(override_company_id)
                if company:
                    logger.debug("middleware.anonymous.x.company.id.dev")
                    return company
                logger.warning("middleware.anonymous.x.company.id")

        subdomain = extract_subdomain(host)
        if not subdomain:
            logger.debug("middleware.anonymous.host")
            return None

        company_id = await self._cached_subdomain_to_company_id(subdomain)
        if not company_id:
            logger.debug("middleware.anonymous.host.subdomain_repo")
            return None

        company = await self._cached_company(company_id)
        if company:
            logger.debug("auth.company.anonymous_subdomain", subdomain=subdomain)
            return company
        logger.debug("middleware.anonymous.company_id.company")
        return None

    async def _assert_company_membership(
        self,
        request: Request,
        company_id: str,
        user: User | None,
        *,
        subdomain: str | None = None,
    ) -> None:
        if user is None:
            return
        if await self.has_current_membership(user, company_id):
            return
        if subdomain and request.method == "POST" and request.url.path in _INVITE_ACCEPT_PATHS:
            logger.info(
                "middleware.membership.path",
                user_id=user.user_id,
                company_id=company_id,
                path=request.url.path,
            )
            return
        if subdomain and request.method == "GET" and request.url.path in _IDENTITY_READ_PATHS:
            return
        logger.warning(
            "auth.company.membership_denied",
            user_id=user.user_id,
            company_id=company_id,
            subdomain=subdomain,
        )
        raise HTTPException(
            status_code=403,
            detail=f"You do not have access to company {subdomain or company_id}",
        )

    def _x_company_id_must_match_company_subdomain(
        self, request: Request, subdomain_company_id: str
    ) -> None:
        override = request.headers.get("X-Company-Id")
        if not override:
            return
        if override != subdomain_company_id:
            logger.warning(
                "auth.company.x_company_id_mismatch",
                override_company_id=override,
                subdomain_company_id=subdomain_company_id,
            )
            raise HTTPException(
                status_code=403,
                detail='X-Company-Id does not match the subdomain host',
            )

    async def _resolve_company_from_host(
        self,
        request: Request,
        token_data: TokenData | None,
        context_type: RouteContextType,
        user: User | None,
    ) -> Company | None:
        host = request.headers.get("host", "")
        subdomain = extract_company_subdomain(host)

        if subdomain:
            company_id = await self._cached_subdomain_to_company_id(subdomain)
            if company_id:
                self._x_company_id_must_match_company_subdomain(request, company_id)
                await self._assert_company_membership(
                    request, company_id, user, subdomain=subdomain
                )
                company = await self._cached_company(company_id)
                if company:
                    logger.debug("auth.company.from_subdomain", subdomain=subdomain, company_id=company_id)
                    return company
                raise HTTPException(
                    status_code=404, detail=f"Company not found for subdomain: {subdomain}"
                )
            if settings.server.env == "production":
                raise HTTPException(
                    status_code=404,
                    detail=f"Company not found for subdomain: {subdomain}",
                )
            logger.warning(
                "company_resolver.subdomain_missing_registry_nonprod_fallback",
                subdomain=subdomain,
                host=host,
                path=request.url.path,
            )

        if context_type == "frontend":
            logger.info("auth.company.frontend_no_subdomain", host=host)
            return None

        override_company_id = request.headers.get("X-Company-Id")
        if override_company_id and (token_data is not None or settings.server.env != "production"):
            await self._assert_company_membership(request, override_company_id, user)
            company = await self._cached_company(override_company_id)
            if company:
                logger.debug("auth.company.from_header", company_id=override_company_id)
                return company
            logger.warning("auth.company.header_not_found", company_id=override_company_id)

        if token_data and token_data.company_id:
            # Подпись удостоверяет токен. Членство могло измениться с момента его выпуска.
            if token_data.token_type in (TokenType.SESSION, TokenType.API):
                await self._assert_company_membership(request, token_data.company_id, user)
            company = await self._cached_company(token_data.company_id)
            if company:
                logger.debug("auth.company.from_token", company_id=token_data.company_id)
                return company
            raise HTTPException(
                status_code=403, detail=f"Company {token_data.company_id} not found"
            )

        return None

    def has_subdomain(self, request: Request) -> bool:
        host = request.headers.get("host", "")
        if request.headers.get("X-Company-Id"):
            return True
        return extract_subdomain(host) is not None


def build_service_base_url(request: Request, *, include_default_port: bool = False) -> str:
    """Каноничный base URL для request: `scheme://host[:port]`.

    Учитывает reverse-proxy:
    - `X-Forwarded-Proto` (`http`/`https`) перекрывает `request.url.scheme`.
    - `X-Forwarded-Host` перекрывает `Host`-header и `request.url.netloc`.

    Аргументы:
        request: FastAPI/Starlette Request.
        include_default_port: если True, для host без порта добавит
            `:80`/`:443` исходя из scheme.

    Исключения:
        ValueError: scheme не `http`/`https` или host пуст.
    """
    forwarded_proto = (request.headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip().lower()
    scheme = forwarded_proto if forwarded_proto in ("http", "https") else (request.url.scheme or "").strip().lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"build_service_base_url: expected http or https scheme, got {scheme!r}")

    forwarded_host = (request.headers.get("x-forwarded-host") or "").strip()
    host = forwarded_host or (request.headers.get("host") or "").strip() or (request.url.netloc or "").strip()
    if not host:
        raise ValueError('build_service_base_url: host is not defined (no X-Forwarded-Host, Host header, netloc)')

    if include_default_port and ":" not in host:
        if request.url.port:
            host = f"{host}:{request.url.port}"
        elif scheme == "https":
            host = f"{host}:443"
        elif scheme == "http":
            host = f"{host}:80"

    return f"{scheme}://{host}"


def mcp_issuer(request: Request) -> str:
    origin = build_service_base_url(request)
    url = urlsplit(origin)
    if (
        not url.hostname
        or url.netloc != request.headers.get("host")
        or url.username is not None
        or origin != f"{url.scheme}://{url.netloc}"
        or not re.fullmatch(r"[a-z0-9.-]+(?::\d{1,5})?", url.netloc)
        or not is_supported_domain(url.hostname)
        or (url.scheme != "https" and (settings.server.env == "production" or url.hostname not in {"localhost","127.0.0.1"}))
    ):
        raise ValueError("Invalid issuer")
    return origin
