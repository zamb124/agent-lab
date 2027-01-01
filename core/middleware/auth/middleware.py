"""
Компактный AuthMiddleware с декларативной конфигурацией.

Внутренний слой по отношению к AccessLogMiddleware: request_id и trace_id
уже забиндены в лог-контекст и доступны через `request.state.request_id`
и `request.state.trace_id`. AuthMiddleware дополняет лог-контекст полями
user/company/session/namespace при успешной авторизации; снятие скоупа
делает AccessLogMiddleware.
"""

import hashlib
from datetime import timedelta
from typing import override
from urllib.parse import urlencode

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response
from starlette.types import ASGIApp

from core.app_state import (
    read_reissue_auth_token,
    read_session_token_override,
    require_platform_app_state,
    require_request_trace_id,
)
from core.authz.service import AuthzService
from core.context import reset_context, set_context
from core.context.job_context import resolve_user_roles_in_company
from core.di.boundary import require_di
from core.di.platform import PlatformDi
from core.errors.boundary import PlatformAccessDeniedError, PlatformUnavailableError
from core.frontend.mobile_discovery import guest_destination
from core.i18n import t
from core.identity.legal_access import check_workspace
from core.identity.mcp_access import (
    ACCESS_PREFIX,
    REVIEW_PATH,
    review_path,
)
from core.identity.mcp_clients import OAUTH_PATH, RESOURCE_PATH
from core.identity.runtime_users import ensure_persisted_runtime_user
from core.internal_context_headers import parse_internal_context_headers
from core.logging import bind_log_context, get_logger
from core.logging.attributes import (
    LOG_COMPANY_ID,
    LOG_COMPANY_SUBDOMAIN,
    LOG_NAMESPACE,
    LOG_SESSION_ID,
    LOG_USER_ID,
)
from core.models.api_key import ApiKeyRecord
from core.models.context_models import Context
from core.models.identity_models import Company, User, UserStatus
from core.platform_brand.resolver import resolve_brand_domain, resolve_brand_or_primary
from core.search.public import PUBLIC_SEARCH_SESSION_ISSUER, public_search_access
from core.types import model_json_object
from core.utils.auth_session_rebind import attach_session_auth_cookie, rebind_session_to_company
from core.utils.domain import extract_subdomain, get_protocol, is_supported_domain
from core.utils.time import format_instant, utcnow
from core.utils.tokens import TokenData, TokenType, get_token_service

from .company_access_error_page import (
    build_company_access_error_response,
    http_exception_detail_to_str,
)
from .company_resolver import CompanyResolver, mcp_challenge, mcp_issuer, page_target
from .context_factory import ContextFactory
from .platform_handlers import get_platform_handler
from .route_config import (
    RouteContextType,
    RouteMatcher,
    RouteRule,
    browser_request_accepts_company_access_error_html,
    browser_request_allows_spa_fallback,
    path_allows_spa_fallback,
)

logger = get_logger(__name__)

EMBED_SESSION_TOKEN_REQUIRED_SCOPES = {"agents:read", "agents:write"}


class CompanyCreationRequired(Exception):
    """Переход из оболочки на домен компании или к выбору компании."""

    def __init__(self, destination: str = "/select-company") -> None:
        super().__init__(destination)
        self.destination: str = destination


async def _mcp_login(request: Request, path: str) -> Response:
    try:
        issuer = mcp_issuer(request)
        target = issuer + path
        if path.startswith(REVIEW_PATH):
            target = issuer + review_path(path.removeprefix(REVIEW_PATH),request.query_params["namespace"])
        if path == OAUTH_PATH + "/authorize":
            query = request.query_params
            access = require_di(request, PlatformDi).mcp_access
            if "resume" in query and len(query.multi_items()) == 1:
                ticket = query["resume"]
            else:
                ticket = await access.remember_login(issuer, str(query), query["client_id"])
            target += "?" + urlencode({"resume": ticket})
    except ValueError, KeyError:
        return Response(status_code=400)
    return RedirectResponse(
        url="/login?" + urlencode({"redirect_uri": target}),
        status_code=302,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


class AuthMiddleware(BaseHTTPMiddleware):
    """Middleware для создания контекста запроса"""

    def __init__(self, app: ASGIApp, *, service_name: str) -> None:
        super().__init__(app)
        self._service_name: str = service_name
        self.route_matcher: RouteMatcher = RouteMatcher()
        self.company_resolver: CompanyResolver = CompanyResolver()

    def _resolve_error_page_platform_name(self, request: Request) -> str:
        return resolve_brand_or_primary(request.headers.get("host")).platform_name

    def _trace_id_from_state(self, request: Request) -> str:
        return require_request_trace_id(request)

    @override
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        trace_id = self._trace_id_from_state(request)

        if path == RESOURCE_PATH:
            if self._service_name != "flows":
                return Response(status_code=404)
            # No ambient session, internal context or dev auto-login for guest discovery.
            credentials = request.headers.getlist("authorization")
            if not credentials:
                return await call_next(request)
            if len(credentials) != 1 or not credentials[0].startswith("Bearer ") or not credentials[0][7:].strip():
                return mcp_challenge(request)

        if self.route_matcher.should_skip(path):
            return await call_next(request)

        di = require_di(request, PlatformDi)
        authz = di.authz_service
        company_resolver = self.company_resolver
        context_factory = ContextFactory(
            namespace_service=di.namespace_service,
            authz_service=authz,
        )

        rule = self.route_matcher.match(path)
        if rule and rule.skip:
            return await call_next(request)

        if not rule:
            if path_allows_spa_fallback(path) and browser_request_allows_spa_fallback(request):
                rule = RouteRule(
                    pattern="/*",
                    auth_required=False,
                    context_type="anonymous",
                )
                logger.info("auth.spa_fallback", path=path)
            else:
                logger.debug(
                    "auth.route_not_found",
                    path=path,
                    http_method=request.method,
                )
                return JSONResponse(status_code=404, content={"detail": "Not Found"})

        if not path.startswith(("/openapi", "/docs", "/static")):
            logger.info(
                "auth.route_matched",
                path=path,
                context_type=rule.context_type,
                auth_required=rule.auth_required,
            )

        context_token = None
        try:
            context = await self._create_context(
                request, rule, authz, company_resolver, context_factory, trace_id
            )

            # Сохраняем token_data для эндпоинтов типа /auth/me
            token_data, _ = await self._extract_token(request)
            session_token_data = read_session_token_override(request)
            if session_token_data is not None:
                token_data = session_token_data

            context_token = set_context(context)
            request.state.context = context
            request.state.user = context.user
            request.state.company = context.active_company
            request.state.language = context.language.value
            request.state.user_companies = context.user_companies
            request.state.token_data = token_data

            log_fields: dict[str, str | None] = {LOG_USER_ID: context.user.user_id}
            if context.active_company is not None:
                log_fields[LOG_COMPANY_ID] = context.active_company.company_id
                if context.active_company.subdomain:
                    log_fields[LOG_COMPANY_SUBDOMAIN] = context.active_company.subdomain
            if context.session_id:
                log_fields[LOG_SESSION_ID] = context.session_id
            if context.active_namespace and context.active_namespace != "default":
                log_fields[LOG_NAMESPACE] = context.active_namespace
            if log_fields:
                bind_log_context(**log_fields)

            response = await call_next(request)
            reissue_auth_token = read_reissue_auth_token(request)
            if reissue_auth_token is not None:
                attach_session_auth_cookie(response, request, reissue_auth_token)
            return response

        except (PlatformAccessDeniedError, PlatformUnavailableError) as denied:
            status = 403 if isinstance(denied, PlatformAccessDeniedError) else 503
            if (request.method == "GET" and rule.context_type == "frontend"
                    and browser_request_accepts_company_access_error_html(request)):
                language = context_factory.detect_language(request)
                reason = "release" if status == 503 else "agreement"
                if denied.error_code == "workspace_suspended":
                    reason = "authority"
                return build_company_access_error_response(
                    status, t(f"access_notice.{reason}", language), self._resolve_error_page_platform_name(request),
                    notice_language=language,
                )
            return JSONResponse(
                status_code=status,
                content={"error_code": denied.error_code, "detail": denied.detail},
                headers={"Cache-Control": "private, no-store"},
            )
        except CompanyCreationRequired as redirect:
            return RedirectResponse(url=redirect.destination, status_code=307, headers={"Cache-Control": "no-store"})
        except HTTPException as e:
            accept = request.headers.get("accept", "")
            if path == RESOURCE_PATH:
                if e.status_code == 401:
                    return mcp_challenge(request)
                return JSONResponse(status_code=e.status_code, content={"detail": "Access denied"})
            if e.status_code == 401 and "text/html" in accept:
                if request.method == "GET" and (path in {
                    OAUTH_PATH + "/authorize",
                    OAUTH_PATH + "/connections",
                } or path.startswith(REVIEW_PATH)):
                    return await _mcp_login(request, path)
                destination = guest_destination(request)
                host = request.headers.get("host", "")
                if (
                    destination == "/" and request.method == "GET" and is_supported_domain(host)
                    and (rule.context_type == "frontend" or (rule.context_type == "a2a" and "/session/" in path))
                ):
                    target = f"{get_protocol(host)}://{host}{page_target(request)}"
                    destination = "/login?" + urlencode({"redirect_uri": target})
                return RedirectResponse(url=destination, status_code=302, headers={"Cache-Control": "no-store"})
            if e.status_code in (403, 404) and browser_request_accepts_company_access_error_html(
                request
            ):
                return build_company_access_error_response(
                    e.status_code,
                    http_exception_detail_to_str(e.detail),
                    self._resolve_error_page_platform_name(request),
                )
            return JSONResponse(status_code=e.status_code, content={"detail": e.detail})
        finally:
            if context_token is not None:
                reset_context(context_token)

    async def _create_context(
        self,
        request: Request,
        rule: RouteRule,
        authz: AuthzService,
        company_resolver: CompanyResolver,
        context_factory: ContextFactory,
        trace_id: str,
    ) -> Context:
        """Создает контекст на основе правила маршрутизации"""

        if request.url.path != RESOURCE_PATH and self._auth_disabled_auto_context_allowed(request, rule):
            return await self._create_auth_disabled_auto_context(
                request,
                authz,
                context_factory,
                trace_id,
                rule.context_type,
            )

        internal_context = await self._create_internal_platform_context(
            request,
            rule,
            authz,
            context_factory,
            trace_id,
        )
        if internal_context is not None:
            return internal_context

        # Обработка webhook
        if rule.context_type == "webhook" and rule.channel:
            return await self._handle_webhook(request, rule, context_factory, trace_id)

        # Анонимный контекст (но пробуем загрузить пользователя если токен есть)
        if rule.context_type == "anonymous":
            # Для anonymous контекста компания НЕ требуется (публичные страницы)
            # Извлекаем компанию только если есть субдомен (для публичных страниц компании)
            company = None
            host = request.headers.get("host", "")
            if extract_subdomain(host):
                company = await company_resolver.resolve(request, context_type="anonymous")
            token_data, auth_token = await self._extract_token(request)
            user = await self._get_user(authz, token_data) if token_data else None
            return await context_factory.create(
                request,
                "anonymous",
                company,
                user,
                token_data,
                auth_token=auth_token,
                trace_id=trace_id,
            )

        # Авторизованный контекст
        token_data, auth_token = await self._extract_token(request)

        if rule.auth_required and not token_data:
            raise HTTPException(status_code=401, detail="Unauthorized")

        if (
            token_data is not None
            and token_data.token_type == TokenType.FLOW_UI_SHARE
            and not self._flow_ui_share_path_allowed(request, token_data)
        ):
            raise HTTPException(
                status_code=403,
                detail="Flow UI share token is scoped to one A2A session",
            )

        user = await self._get_user(authz, token_data) if token_data else None

        token_type = token_data.token_type if token_data else None
        is_scoped_runtime = token_type in {
            TokenType.EMBED_SESSION,
            TokenType.FLOW_UI_SHARE,
        }
        if rule.auth_required and not user and not is_scoped_runtime:
            raise HTTPException(status_code=401, detail="User not found")

        company = await company_resolver.resolve(request, token_data, rule.context_type, user=user)

        logger.info(
            "auth.context_resolved",
            path=request.url.path,
            context_type=rule.context_type,
            company_id=company.company_id if company else None,
            host=request.headers.get("host"),
        )

        if request.url.path == RESOURCE_PATH and (
            company is None or company.status != "active" or not token_data
            or token_data.company_id != company.company_id
        ):
            raise HTTPException(status_code=403, detail="Invalid MCP company")

        if rule.context_type == "frontend" and not company:
            if not self.route_matcher.allows_no_subdomain(request.url.path):
                logger.info(
                    "auth.subdomain_required",
                    path=request.url.path,
                )
                if (
                    request.method == "GET" and browser_request_allows_spa_fallback(request)
                    and user and token_data and token_type == TokenType.SESSION
                ):
                    raise CompanyCreationRequired(await company_resolver.page_destination(request, user, token_data))
                raise CompanyCreationRequired()
            logger.info("auth.frontend_no_subdomain_allowed", path=request.url.path)

        delegated = token_type in (TokenType.API, TokenType.EMBED_SESSION, TokenType.FLOW_UI_SHARE)
        if (company and company.status != "deleting" and (rule.auth_required or request.url.path == RESOURCE_PATH or delegated)
                and request.url.path not in {
                    "/frontend/api/companies", "/frontend/api/companies/offer", "/frontend/api/companies/check-slug",
                    "/frontend/api/companies/documents", "/frontend/api/companies/documents/pdf",
                    "/frontend/api/invites/accept", "/frontend/api/invites/offer",
                    "/frontend/api/account-deletion", "/frontend/api/billing/history",
                    "/api/auth/logout", "/frontend/api/auth/logout",
                }):
            host = request.headers.get("host", "")
            domain = resolve_brand_domain(host) if is_supported_domain(host) else None
            _ = await check_workspace(
                company, user.user_id if user else None, domain=domain,
                delegated_at=token_data.iat if token_data and delegated else None,
            )
        # Проверка доступа к удаляемой компании
        if company and company.status == "deleting":
            if not self.route_matcher.allows_deleting_company(request.url.path):
                raise HTTPException(
                    status_code=403,
                    detail='Company is being deleted. Please select another company.',
                )

        # Проверка доступа пользователя к компании (для frontend)
        if user and company and rule.context_type == "frontend":
            if company.company_id not in user.companies:
                if not self.route_matcher.allows_no_subdomain(request.url.path):
                    raise CompanyCreationRequired()

        if (
            user
            and company
            and rule.context_type in ("frontend", "api")
            and token_data
            and token_data.token_type == TokenType.SESSION
            and token_data.company_id
            and token_data.company_id != company.company_id
            and extract_subdomain(request.headers.get("host", "")) is not None
        ):
            if company.company_id in user.companies:
                jwt_str, session_td = await rebind_session_to_company(
                    user=user,
                    company=company,
                )
                request.state.reissue_auth_token = jwt_str
                request.state.session_token_data = session_td
                token_data = session_td
                auth_token = jwt_str
            elif not self.route_matcher.allows_no_subdomain(request.url.path):
                raise HTTPException(
                    status_code=403,
                    detail='You do not have access to the company at this address (subdomain).',
                )

        # Opening a widget must not switch the user's interactive workspace.
        if user and company and token_type != TokenType.EMBED_SESSION and request.url.path != RESOURCE_PATH:
            await self._sync_active_company(user, company)

        return await context_factory.create(
            request,
            rule.context_type,
            company,
            user,
            token_data,
            platform=rule.channel,  # channel используется как platform для webhook
            auth_token=auth_token,
            trace_id=trace_id,
        )

    def _auth_disabled_auto_context_allowed(self, request: Request, rule: RouteRule) -> bool:
        settings = require_platform_app_state(request).settings
        auth = settings.auth
        if auth.enabled:
            return False
        if not auth.dev_auto_context_enabled:
            return False
        if settings.testing:
            return False
        if settings.server.env == "production":
            return False
        return rule.auth_required

    async def _create_auth_disabled_auto_context(
        self,
        request: Request,
        authz: AuthzService,
        context_factory: ContextFactory,
        trace_id: str,
        context_type: RouteContextType,
    ) -> Context:
        settings = require_platform_app_state(request).settings
        auth = settings.auth
        company_id = auth.dev_auto_company_id
        company = await Company.get(company_id)
        if company is None:
            company = Company(
                company_id=company_id,
                name=auth.dev_auto_company_name,
                subdomain=None,
                owner_user_id=auth.dev_auto_user_id,
                members={auth.dev_auto_user_id: ["admin"]},
            )
            _ = await Company.set(company)

        groups = list(dict.fromkeys(auth.dev_auto_groups))
        if not groups:
            raise RuntimeError("auth.dev_auto_groups must be non-empty")
        user = User(
            user_id=auth.dev_auto_user_id,
            name="Dev Auto User",
            status=UserStatus.ACTIVE,
            groups=groups,
            companies={company.company_id: groups},
            active_company_id=company.company_id,
            emails=[f"{auth.dev_auto_user_id}@dev.local"],
        )
        user = await ensure_persisted_runtime_user(
            authz,
            user_id=user.user_id,
            company_id=company.company_id,
            name=user.name,
            roles=groups,
            attributes={"kind": "dev_auto_user"},
            email=user.emails[0],
        )
        logger.warning(
            "auth.disabled_auto_context",
            path=request.url.path,
            user_id=user.user_id,
            company_id=company.company_id,
            context_type=context_type,
        )
        return await context_factory.create(
            request,
            context_type,
            company,
            user,
            token_data=None,
            auth_token=None,
            trace_id=trace_id,
        )

    async def _create_internal_platform_context(
        self,
        request: Request,
        rule: RouteRule,
        authz: AuthzService,
        context_factory: ContextFactory,
        trace_id: str,
    ) -> Context | None:
        try:
            internal = parse_internal_context_headers(request.headers)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        if internal is None:
            return None
        company = await Company.get(internal.company_id)
        if company is None:
            raise HTTPException(status_code=403, detail=f"Company {internal.company_id} not found")
        user = await User.get(internal.user_id)
        publication = internal.publication
        if publication is not None and (
            user is None or user.status != UserStatus.ACTIVE or publication.expires_at <= utcnow()
            or publication.visitor_id not in (internal.user_id, internal.initiator_user_id)
        ):
            raise HTTPException(status_code=403, detail="Invalid publication context")
        if user is None:
            user = await ensure_persisted_runtime_user(
                authz,
                user_id=internal.user_id,
                company_id=company.company_id,
                name="Platform Runtime User",
                roles=["guest"],
                attributes={"kind": "internal_platform_context"},
            )
        is_member = company.company_id in user.companies or user.user_id in company.members
        if publication is not None and publication.visitor_id == user.user_id:
            roles = ["guest"]
            user = user.as_public_visitor(company.company_id)
        elif is_member:
            roles = resolve_user_roles_in_company(user, company)
        elif user.attributes.get("runtime_identity") is True:
            # Runtime-идентичность (публикатор событий, воркеры, system-init) работает от имени
            # любой компании; права решает OpenFGA (tuples пишет владелец операции), roster и
            # FGA здесь не трогаем — иначе guest затёр бы owner/admin, выданные инициализацией.
            roles = ["guest"]
        else:
            raise HTTPException(
                status_code=403,
                detail=f"User {internal.user_id} is not a member of company {company.company_id}",
            )
        auth_token = get_token_service().create_token(
            user_id=user.user_id,
            company_id=company.company_id,
            roles=roles,
        )
        context = await context_factory.create(
            request,
            rule.context_type,
            company,
            user,
            token_data=None,
            auth_token=auth_token,
            trace_id=trace_id,
        )
        # Доверенная цепочка исполнения: initiator/session приходят только внутри
        # подписанного envelope — внешний caller выразить их не может (scopes.mdc).
        if publication is not None:
            context.metadata["public_embed"] = model_json_object(publication)
        if internal.initiator_user_id is not None:
            context.metadata["initiator_user_id"] = internal.initiator_user_id
        if internal.session_id is not None:
            context.session_id = internal.session_id
        return context

    async def _handle_webhook(
        self,
        request: Request,
        rule: RouteRule,
        context_factory: ContextFactory,
        trace_id: str,
    ) -> Context:
        """Обрабатывает webhook запросы"""
        platform = rule.channel
        if platform is None:
            raise HTTPException(status_code=400, detail="Webhook platform is not configured")
        handler = get_platform_handler(platform)

        company = await handler.extract_company_from_webhook_path(request.url.path, platform)

        user, metadata = await handler.create_user_from_request(request, company)

        context = await context_factory.create(
            request, "webhook", company, user, platform=platform, trace_id=trace_id
        )
        context.metadata.update(metadata)

        logger.info(
            "auth.webhook_context_resolved",
            platform=platform,
            company_id=company.company_id if company else None,
        )
        return context

    async def _extract_token(
        self,
        request: Request,
    ) -> tuple[TokenData | None, str | None]:
        """
        Извлекает и валидирует токен из запроса.

        Возвращает:
            tuple: (token_data, raw_token) - данные токена и сам токен для межсервисных запросов
        """
        token = request.cookies.get("auth_token")
        path = request.url.path
        is_public_path = path.startswith(("/openapi", "/docs", "/static"))

        if not is_public_path:
            logger.debug(
                "auth.cookie_lookup",
                path=path,
                cookie_present=bool(token),
            )

        token_from_authorization = False
        auth_header = request.headers.get("authorization", "")
        if auth_header.startswith("Bearer "):
            # Explicit Authorization wins over session cookie so scoped tokens
            # (embed / Flow UI share) are not shadowed by an ambient login.
            token = auth_header[7:]
            token_from_authorization = True
            if not is_public_path:
                logger.debug("auth.bearer_token_used", path=path)

        if not token:
            return None, None

        if token.startswith(ACCESS_PREFIX):
            if not token_from_authorization or path != RESOURCE_PATH or request.method != "POST":
                return None, None
            try:
                issuer = mcp_issuer(request)
            except ValueError:
                return None, None
            access = require_di(request, PlatformDi).mcp_access
            claims = await access.claims(token,issuer)
            return claims, token if claims else None

        if token_from_authorization and token.count(".") != 2:
            if path.startswith("/v1/"):
                return None, None
            api_key_token_data = await self._build_api_key_token_data(
                raw_token=token,
                path=path,
                method=request.method,
            )
            if api_key_token_data is None:
                logger.warning("auth.api_key_invalid", path=path)
                return None, None
            return api_key_token_data, token

        token_service = get_token_service()
        token_data = token_service.validate_token(token)

        if token_data:
            if (token_data.token_type == TokenType.EMBED_SESSION
                    and token_data.metadata.get("issued_by") == PUBLIC_SEARCH_SESSION_ISSUER
                    and not public_search_access(token_data.metadata, path, request.method)):
                raise HTTPException(status_code=403, detail="Action not permitted for this search session")
            if not is_public_path:
                logger.debug(
                    "auth.token_valid",
                    user_id=token_data.user_id,
                    company_id=token_data.company_id,
                )
        else:
            logger.warning("auth.token_invalid", path=path)

        return token_data, token if token_data else None

    @staticmethod
    def _required_api_key_scopes_for_path(path: str, method: str) -> set[str]:
        if path.startswith("/networkle/api/v1/"):
            operation = path.removeprefix("/networkle/api/v1/").rstrip("/")
            if method in {"GET", "HEAD"} or method == "POST" and operation in {
                "entities/query", "memory/catalog", "memory/policy/get",
                "memory/read", "memory/recall", "namespaces/reflect",
            }:
                return {"networkle:read"}
            return {"networkle:write"}
        if path.startswith("/frontend/api/embed/configs/") and path.endswith("/session-token"):
            return EMBED_SESSION_TOKEN_REQUIRED_SCOPES
        return set()

    @staticmethod
    def _flow_ui_share_path_allowed(request: Request, token_data: TokenData) -> bool:
        flow_id = token_data.metadata.get("flow_ui_share_flow_id")
        if not isinstance(flow_id, str) or not flow_id:
            return False
        path = request.url.path.rstrip("/")
        roots = {
            f"/api/v1/{flow_id}",
            f"/flows/api/v1/{flow_id}",
        }
        if request.method.upper() == "POST" and path in roots:
            return True
        if request.method.upper() in {"GET", "HEAD"} and any(
            path == f"{root}/interface" for root in roots
        ):
            return True
        return False

    async def _build_api_key_token_data(
        self,
        *,
        raw_token: str,
        path: str,
        method: str,
    ) -> TokenData | None:
        if not raw_token.startswith("hum_"):
            return None
        key_hash = hashlib.sha256(raw_token.encode()).hexdigest()
        api_key_record = await ApiKeyRecord.active_by_hash(key_hash)
        if api_key_record is None:
            return None

        required_scopes = self._required_api_key_scopes_for_path(path, method)
        if required_scopes and not (set(api_key_record.scopes) & required_scopes):
            return None

        await ApiKeyRecord.touch_last_used(
            key_id=api_key_record.key_id,
            company_id=api_key_record.company_id,
        )
        now = utcnow()
        return TokenData(
            user_id=api_key_record.created_by,
            company_id=api_key_record.company_id,
            roles=[],
            token_type=TokenType.API,
            iat=api_key_record.created_at,
            exp=now + timedelta(days=365),
            metadata={
                "auth_kind": "api_key",
                "api_key_id": api_key_record.key_id,
                "api_key_scopes": api_key_record.scopes,
            },
        )

    async def _get_user(self, authz: AuthzService, token_data: TokenData) -> User | None:
        """Получает пользователя по данным токена"""
        user = await User.get(token_data.user_id)
        if (token_data.token_type == TokenType.EMBED_SESSION
                and token_data.metadata.get("issued_by") == PUBLIC_SEARCH_SESSION_ISSUER):
            if user is None or user.status != UserStatus.ACTIVE:
                raise HTTPException(status_code=403, detail="Search session is no longer active")
            # Scope roles to this request. A search must never enroll an account in System.
            return user.as_public_visitor(token_data.company_id)
        if (token_data.token_type == TokenType.EMBED_SESSION and "public_embed_revision" in token_data.metadata
                and (user is None or user.status != UserStatus.ACTIVE)):
            raise HTTPException(status_code=403, detail="Guest session is no longer active")
        if user is None and token_data.token_type in {
            TokenType.EMBED_SESSION,
            TokenType.FLOW_UI_SHARE,
        }:
            is_share = token_data.token_type == TokenType.FLOW_UI_SHARE
            user = await ensure_persisted_runtime_user(
                authz,
                user_id=token_data.user_id,
                company_id=token_data.company_id,
                name="Shared Flow UI Viewer" if is_share else "Embed Guest",
                roles=["guest"],
                attributes={
                    "kind": "flow_ui_share_viewer" if is_share else "embed_session_guest",
                    "token_expires_at": format_instant(token_data.exp),
                    "embed_id": token_data.metadata.get("embed_id"),
                    "embed_flow_id": token_data.metadata.get("embed_flow_id"),
                    "embed_branch_id": token_data.metadata.get("embed_branch_id"),
                    "issued_by": token_data.metadata.get("issued_by"),
                    "flow_ui_share_grant_id": token_data.metadata.get(
                        "flow_ui_share_grant_id"
                    ),
                },
            )
        if user:
            logger.debug("auth.user_loaded", user_id=token_data.user_id)
        return user

    async def _sync_active_company(
        self, user: User, company: Company
    ) -> None:
        """Синхронизирует активную компанию пользователя"""
        if user.active_company_id != company.company_id:
            logger.info(
                "auth.active_company_switched",
                previous_company_id=user.active_company_id,
                company_id=company.company_id,
            )
            user.active_company_id = company.company_id
            _ = await User.set(user)
