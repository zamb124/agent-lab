"""
Определение компании из запроса.
"""


import re
from urllib.parse import quote_from_bytes, urlencode, urlsplit

from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse

from core.config import settings
from core.identity.mcp_access import PROTECTED_METADATA
from core.identity.mcp_clients import OAUTH_PATH, RESOURCE_PATH
from core.identity.membership_revocation import get_membership_revocation_registry
from core.logging import get_logger
from core.models.identity_models import Company, User
from core.utils.domain import (
    build_company_subdomain_absolute_url,
    extract_company_subdomain,
    extract_subdomain,
    get_protocol,
    is_supported_domain,
    local_base_domain,
)
from core.utils.tokens import TokenData, TokenType

from .route_config import RouteContextType

logger = get_logger(__name__)
# Для просмотра условий и принятия приглашения у пользователя ещё нет членства.
_INVITE_ENTRY_PATHS = frozenset({
    "/api/invites/accept",
    "/frontend/api/invites/offer",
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


def page_target(request: Request) -> str:
    """Keep escaped path segments and repeated query keys across browser redirects."""
    raw = request.scope.get("raw_path") or request.url.path.encode()
    path = quote_from_bytes(raw, safe="/%:@!$&'()*+,;=-._~")
    query = quote_from_bytes(request.url.query.encode(), safe="/%?:@!$&'()*+,;=-._~")
    return path + ("?" + query if query else "")


class CompanyResolver:
    """Resolve one fresh company per request. Its mutable provider settings cannot outlive the request."""

    @staticmethod
    async def has_current_membership(user: User, company_id: str) -> bool:
        """Пользователь прочитан при аутентификации. Отзыв мог произойти после чтения."""
        return company_id in user.companies and not await get_membership_revocation_registry().is_revoked(
            user.user_id, company_id
        )

    async def page_destination(self, request: Request, user: User, session: TokenData) -> str:
        """Only navigate. The destination host still resolves membership and binds the session."""
        host = request.headers.get("host", "")
        target = page_target(request)
        # A different device can change user.active_company_id independently of this browser.
        company_id = session.company_id
        if company_id not in user.companies and len(user.companies) == 1:
            company_id = next(iter(user.companies))
        if await self.has_current_membership(user, company_id):
            company = await Company.get(company_id)
            if company and company.status == "active" and company.subdomain:
                try:
                    path, _, query = target.partition("?")
                    return build_company_subdomain_absolute_url(
                        host_header=host, url_scheme=get_protocol(host), path=path, query=query,
                        company_subdomain=company.subdomain,
                    )
                except ValueError:
                    # A development server addressed by IP has no tenant DNS.
                    logger.info("auth.company.no_dns", host=host)
        return "/select-company?" + urlencode({"return_path": target})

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
            company = await Company.get(company_id)
            if company is None:
                raise HTTPException(status_code=403, detail="Invalid embed company")
            return company
        return await self._resolve_company_from_host(request, token_data, context_type, user)

    async def _resolve_anonymous(self, request: Request) -> Company | None:
        host = request.headers.get("host", "")

        override_company_id = request.headers.get("X-Company-Id")
        if override_company_id:
            if settings.server.env != "production":
                company = await Company.get(override_company_id)
                if company:
                    logger.debug("middleware.anonymous.x.company.id.dev")
                    return company
                logger.warning("middleware.anonymous.x.company.id")

        subdomain = extract_subdomain(host)
        if not subdomain:
            logger.debug("middleware.anonymous.host")
            return None

        company = await Company.by_subdomain(subdomain)
        if company:
            logger.debug("auth.company.anonymous_subdomain", subdomain=subdomain)
        return company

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
        if subdomain and request.method == "POST" and request.url.path in _INVITE_ENTRY_PATHS:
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
            company = await Company.by_subdomain(subdomain)
            if company is not None:
                if company.status != "active" and request.url.path.startswith(OAUTH_PATH + "/"):
                    raise HTTPException(status_code=404, detail="Not Found")
                company_id = company.company_id
                self._x_company_id_must_match_company_subdomain(request, company_id)
                await self._assert_company_membership(
                    request, company_id, user, subdomain=subdomain
                )
                logger.debug("auth.company.from_subdomain", subdomain=subdomain, company_id=company_id)
                return company
            if settings.server.env == "production" or request.url.path == RESOURCE_PATH or request.url.path.startswith(OAUTH_PATH + "/"):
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
            company = await Company.get(override_company_id)
            if company:
                logger.debug("auth.company.from_header", company_id=override_company_id)
                return company
            logger.warning("auth.company.header_not_found", company_id=override_company_id)

        if token_data and token_data.company_id:
            # Подпись удостоверяет токен. Членство могло измениться с момента его выпуска.
            if token_data.token_type in (TokenType.SESSION, TokenType.API):
                await self._assert_company_membership(request, token_data.company_id, user)
            company = await Company.get(token_data.company_id)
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
    subdomain = extract_subdomain(url.netloc)
    if (
        len(request.headers.getlist("host")) != 1
        or len(request.headers.getlist("x-forwarded-host")) > 1
        or len(request.headers.getlist("x-forwarded-proto")) > 1
        or request.headers.get("x-forwarded-proto", url.scheme) != url.scheme
        or (subdomain and ("." in subdomain or not extract_company_subdomain(url.netloc)))
        or not url.hostname
        or url.netloc != request.headers.get("host")
        or url.username is not None
        or origin != f"{url.scheme}://{url.netloc}"
        or not re.fullmatch(r"[a-z0-9.-]+(?::\d{1,5})?", url.netloc)
        or not is_supported_domain(url.hostname)
        or (settings.server.env == "production" and (local_base_domain(url.hostname) or url.port is not None))
        or url.port == 0
        or (url.scheme != "https" and (settings.server.env == "production" or url.hostname not in {"localhost","127.0.0.1"}))
    ):
        raise ValueError("Invalid issuer")
    return origin


def mcp_challenge(request: Request) -> Response:
    try:
        metadata = mcp_issuer(request) + PROTECTED_METADATA
    except ValueError:
        return Response(status_code=400)
    return JSONResponse(
        status_code=401,
        content={"detail": "Unauthorized"},
        headers={"WWW-Authenticate": f'Bearer resource_metadata="{metadata}"'},
    )


async def public_mcp_issuer(request: Request) -> str:
    """Resolve a public tenant using the issuer host alone."""
    issuer = mcp_issuer(request)
    subdomain = extract_company_subdomain(request.headers["host"])
    if subdomain:
        company = await Company.by_subdomain(subdomain)
        if company is None or company.status != "active":
            raise HTTPException(status_code=404, detail="Not Found")
    return issuer
