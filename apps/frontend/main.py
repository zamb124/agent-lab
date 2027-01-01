""" "
Сервис frontend — FastAPI-приложение для управления платформой
"""

import asyncio
from pathlib import Path
from urllib.parse import quote, urlparse

from fastapi import Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from apps.frontend.api.account_deletion import router as account_deletion_router
from apps.frontend.api.ai_providers import router as ai_providers_router
from apps.frontend.api.api_keys import router as api_keys_router
from apps.frontend.api.auth import router as auth_router
from apps.frontend.api.authz_explorer import router as authz_explorer_router
from apps.frontend.api.billing import router as billing_router
from apps.frontend.api.companies import router as companies_router
from apps.frontend.api.company_storages import router as company_storages_router
from apps.frontend.api.dashboard import router as dashboard_router
from apps.frontend.api.design_system import router as design_system_router
from apps.frontend.api.desktop_auth import router as desktop_auth_router
from apps.frontend.api.embed_configs import router as embed_configs_router
from apps.frontend.api.inference import router as inference_router
from apps.frontend.api.invites import router as invites_router
from apps.frontend.api.leads import lead_requests_router, leads_router
from apps.frontend.api.mcp_oauth import router as mcp_oauth_router
from apps.frontend.api.namespaces import router as namespaces_router
from apps.frontend.api.payments_webhook import router as payments_webhook_router
from apps.frontend.api.platform_billing import router as platform_billing_router
from apps.frontend.api.platform_llm_model_scores import (
    router as platform_llm_model_scores_router,
)
from apps.frontend.api.platform_tracing import router as platform_tracing_router
from apps.frontend.api.public_desktop_downloads import router as public_desktop_downloads_router
from apps.frontend.api.public_docs_assistant import router as public_docs_assistant_router
from apps.frontend.api.public_embed_page import router as public_embed_page_router
from apps.frontend.api.public_landing_agents import router as public_landing_agents_router
from apps.frontend.api.public_search import router as public_search_router
from apps.frontend.api.public_serving import public_router
from apps.frontend.api.public_site import router as public_site_router
from apps.frontend.api.services import router as services_router
from apps.frontend.api.settings import router as settings_router
from apps.frontend.api.team import router as team_router
from apps.frontend.config import (
    FrontendSettings,
    get_frontend_settings,
)
from apps.frontend.di import Di, FrontendDi
from apps.frontend.realtime.command_router import FRONTEND_OPERATIONS
from apps.frontend.seo.analytics_middleware import SeoAnalyticsMiddleware
from apps.frontend.services.docs_assistant_bootstrap import schedule_docs_assistant_bootstrap
from apps.frontend.services.flow_embed_page_html import build_flow_embed_page_html
from apps.frontend.services.flow_preview_guest_html import (
    build_flow_preview_guest_html,
    build_flow_preview_unavailable_html,
)
from apps.frontend.services.flow_ui_shared_session_html import (
    build_flow_ui_shared_session_html,
)
from apps.frontend.services.router_catalog import publish_catalogs
from apps.frontend.services.seo_snapshot_service import SeoSnapshotService
from core.a2a.client_tools import LINNEX_AGENT_WEBVIEW_ORIGINS
from core.ai.runtime import invalidate_voice_platform_pronunciation_cache
from core.api.router_control import RouterControlHttp
from core.api.router_protocol import ROUTER_CONTROL_PATH
from core.app import create_service_app
from core.app.health_payload import build_health_payload
from core.app.spa import mount_core_frontend, resolve_ui_static_dir
from core.app_state import get_request_correlation_ids
from core.authz.service import AuthzService
from core.billing.service import BillingService
from core.capabilities import CapabilityCallResponse
from core.capabilities.catalog import invoke_connected
from core.capabilities.models import DelegatedRead
from core.capabilities.operations import admitted_action
from core.clients.payment import PaymentProviderFactory
from core.clients.rag_client import RagClient
from core.clients.redis_client import RedisClient
from core.clients.service_client import ServiceClientError
from core.clients.tts_pronunciation.models import (
    PronunciationRule,
    PronunciationRuleKind,
    PronunciationRuleWrite,
)
from core.config import get_settings
from core.config.testing import is_testing
from core.di import recipe
from core.frontend.mobile_discovery import set_related_app
from core.geoip import get_geoip_resolver
from core.identity.demo_bootstrap import ensure_demo_company_and_user
from core.identity.flow_preview_handoff import (
    consume_flow_preview_handoff,
    peek_flow_preview_handoff,
)
from core.identity.system_bootstrap import ensure_system_admin_membership
from core.logging import get_logger
from core.mail.service import MailService
from core.middleware.auth.company_resolver import build_service_base_url
from core.platform_brand.resolver import (
    resolve_brand,
)
from core.short_links.kinds import SHORT_LINK_KIND_FLOW_PREVIEW_EMBED
from core.short_links.models import PlatformShortLink
from core.short_links.payloads import FlowPreviewEmbedPayload
from core.types import JsonObject, parse_json_object
from core.utils.background import run_with_log_context
from core.utils.time import utcnow
from core.websocket import WsCommandError

logger = get_logger(__name__)
_FRONTEND_DEV_CORS_ORIGIN_REGEX = (
    r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
    r"|"
    r"^https?://([a-z0-9-]+\.)*lvh\.me(:\d+)?$"
)


def _flow_preview_preferred_lang(request: Request) -> str:
    """ru | en по Accept-Language (первый упомянутый язык)."""
    header = (request.headers.get("accept-language") or "").lower()
    for part in header.split(","):
        token = part.split(";")[0].strip()
        if not token:
            continue
        if token.startswith("en"):
            return "en"
        if token.startswith("ru"):
            return "ru"
    return "ru"


def _flow_preview_unavailable_response(request: Request) -> Response:
    lang = _flow_preview_preferred_lang(request)
    correlation = get_request_correlation_ids(request)
    request_id = correlation.request_id if correlation is not None else None
    body = build_flow_preview_unavailable_html(lang=lang, request_id=request_id)
    return Response(status_code=404, content=body, media_type="text/html; charset=utf-8")


def _short_link_redirect_location(target: str) -> str:
    """Относительный path+query: браузер остаётся на том же host:port, что и GET /l/{code}.

    В development DevInterServiceProxyMiddleware пересылает /sync/* на server.sync_service_url.
    Абсолютный URL из platform_public_base_url не используется в Location, чтобы не уводить
    на другой домен и не зависеть от совпадения host с запросом.
    """
    p = urlparse(target)
    loc = p.path
    if p.query:
        loc = f"{loc}?{p.query}"
    return loc


async def _seed_platform_pronunciation_rules() -> None:
    """Засевает платформенные правила произношения при первом старте (идемпотентно)."""
    if not get_settings().voice.tts.pronunciation_seed_enabled:
        return
    existing = await PronunciationRule.list_for_company_scope_by_created_at_asc(company_id=None)
    existing_patterns = {(r.kind, r.pattern, r.language) for r in existing}

    seed_rules: list[tuple[PronunciationRuleKind, str, str, str]] = [
        ("alias", "Хуманитик", "хуманитэк", "ru"),
        ("alias", "Linnex", "хуманитэк", "ru"),
        ("alias", "linnex", "хуманитэк", "ru"),
        ("stress", "Хуманитик", "хум+анитэк", "ru"),
        ("stress", "linnex", "хум+анитэк", "ru"),
    ]
    for kind, pattern, replacement, lang in seed_rules:
        if (kind, pattern, lang) not in existing_patterns:
            _ = await PronunciationRule.create_for_company_scope(
                company_id=None,
                rule=PronunciationRuleWrite(
                    kind=kind,
                    pattern=pattern,
                    replacement=replacement,
                    language=lang,
                    word_boundary=True,
                    case_sensitive=False,
                    note="Платформенное правило (seed)",
                ),
            )
    invalidate_voice_platform_pronunciation_cache()
    logger.info("frontend.pronunciation_seed_applied")


_DEMO_BOOTSTRAP_ATTEMPTS = 6
_DEMO_BOOTSTRAP_RETRY_SEC = 10.0


async def _bootstrap_demo_company(authz_service: AuthzService) -> None:
    """Демо-seed идемпотентен и не нужен для обслуживания запросов.

    На холодном роллауте flows ещё не принимает — seed ждёт в фоне,
    под не падает и обслуживает трафик сразу.
    """
    for attempt in range(1, _DEMO_BOOTSTRAP_ATTEMPTS + 1):
        try:
            await ensure_demo_company_and_user(authz=authz_service)
            return
        except ServiceClientError as exc:
            if attempt == _DEMO_BOOTSTRAP_ATTEMPTS:
                logger.error(
                    "identity.demo.bootstrap_failed",
                    error=str(exc),
                    attempts=_DEMO_BOOTSTRAP_ATTEMPTS,
                )
                return
            await asyncio.sleep(_DEMO_BOOTSTRAP_RETRY_SEC)


async def frontend_startup(
    redis_client: RedisClient,
    authz_service: AuthzService,
    mail_service: MailService,
    billing_service: BillingService,
    seo_snapshot_service: SeoSnapshotService,
    rag_client: RagClient,
    router_http: RouterControlHttp,
) -> None:
    await redis_client.connect()
    logger.info("frontend.redis.connected")

    geoip = get_frontend_settings().geoip
    if geoip.enabled:
        # ~1с синхронного парсина CSV — вне event loop; отсутствие файла
        # при включённом geoip = ошибка конфигурации, падает стартап.
        resolver = get_geoip_resolver(geoip)
        _ = await asyncio.to_thread(resolver.country_of, "0.0.0.0")

    PaymentProviderFactory.initialize(get_settings().payment_providers)
    if is_testing():
        return
    _ = await ensure_system_admin_membership(
        authz=authz_service,
    )
    if router_http.access and router_http.access.catalog_revision:
        _catalog_task = run_with_log_context(
            publish_catalogs(router_http.access, get_settings().database.shared_url),
            name="frontend.router_catalog",
            background_kind="polling",
        )
    _demo_task = run_with_log_context(
        _bootstrap_demo_company(authz_service),
        name="frontend.demo_bootstrap",
        background_kind="startup",
    )
    if get_settings().mail.system.enabled:
        reconcile_result = await mail_service.reconcile_system()
        logger.info(
            "mail.system.reconcile",
            connection_ensured=reconcile_result.connection_ensured,
            role_count=len(reconcile_result.role_mailboxes_ensured),
            user_count=len(reconcile_result.user_bindings_ensured),
            role_missing_password_count=len(reconcile_result.role_mailboxes_missing_password),
            user_missing_password_count=len(reconcile_result.user_bindings_missing_password),
        )
    await _seed_platform_pronunciation_rules()
    n = await billing_service.ensure_settlement_rules_materialized_for_all_companies()
    logger.info("frontend.settlement", n=n)

    logger.info("frontend.event")
    schedule_docs_assistant_bootstrap(
        rag_client=rag_client,
        project_root=Path(__file__).resolve().parents[2],
    )
    _warmup_task = run_with_log_context(
        seo_snapshot_service.warmup_public_pages(),
        name="frontend.seo_snapshot_warmup",
        background_kind="polling",
    )


# Приложение собирает create_service_app: middleware и FrontendDi.
_frontend_settings = get_frontend_settings()
_frontend_cors_regex = _frontend_settings.cors_allow_origin_regex
_frontend_cors_origins = list(
    dict.fromkeys([*_frontend_settings.cors_allow_origins, *LINNEX_AGENT_WEBVIEW_ORIGINS])
)
if _frontend_cors_regex is None and _frontend_settings.server.debug and not is_testing():
    _frontend_cors_regex = _FRONTEND_DEV_CORS_ORIGIN_REGEX

_UI_PATH = Path(__file__).parent / "ui"
_UI_STATIC_PATH = resolve_ui_static_dir(_UI_PATH)

app = create_service_app(
    "frontend",
    FrontendSettings,
    FrontendDi,
    database="shared_url",
    operations=FRONTEND_OPERATIONS,
    extra_middlewares=[(SeoAnalyticsMiddleware, {})],
    lifecycle=(recipe(frontend_startup),),
    routers=[],
    services_spa_index=_UI_STATIC_PATH / "index.html",
    pages_routers=[
        auth_router,
        companies_router,
        embed_configs_router,
        public_embed_page_router,
        public_landing_agents_router,
        public_desktop_downloads_router,
        public_docs_assistant_router,
        public_search_router,
        public_site_router,
        design_system_router,
        invites_router,
        team_router,
        authz_explorer_router,
        dashboard_router,
        namespaces_router,
        api_keys_router,
        inference_router,
        desktop_auth_router,
        billing_router,
        settings_router,
        company_storages_router,
        ai_providers_router,
        services_router,
        account_deletion_router,
        leads_router,
        lead_requests_router,
        platform_tracing_router,
        platform_billing_router,
        platform_llm_model_scores_router,
        payments_webhook_router,
    ],
    title="Platform Management",
    description="Управление платформой: авторизация, компании, биллинг",
    version="1.0.0",
    api_version=None,
    documentation_gateway_prefix="frontend",
    cors_origins=_frontend_cors_origins,
    cors_allow_origin_regex=_frontend_cors_regex,
)

@app.post(ROUTER_CONTROL_PATH, include_in_schema=False)
async def route_model_operation(request: Request, action: str, di: Di) -> JSONResponse:
    return await di.router_http.handle(request, action)


# Т-Банк шлёт уведомления на URL без префикса сервиса (`/api/v1/payments/...`).
# Иначе POST попадает на SPA `GET /{full_path:path}` и даёт 405.
@app.post("/frontend/api/internal/capabilities", include_in_schema=False)
async def perform_operation(body: Request, di: Di) -> CapabilityCallResponse:
    command = await admitted_action(body, di.redis_client, di.authz_service, "frontend")
    if isinstance(command, DelegatedRead):
        method = di.platform_domains.connected[command.operation.replace(".", "_")]
        return await invoke_connected(command, "frontend", di.mcp_access, method)
    return await di.platform_operations.invoke(command.target())


app.include_router(payments_webhook_router, tags=["payments-webhook-root"])
app.include_router(mcp_oauth_router)
app.include_router(public_site_router)
app.include_router(public_desktop_downloads_router)

# Монтирование core/frontend (общая библиотека) - СНАЧАЛА монтируем статику!
mount_core_frontend(app)

# Монтирование apps/frontend/ui (само приложение; ui-dist/ после `npm run build:ui`)
if _UI_STATIC_PATH.exists():
    app.mount("/static/frontend", StaticFiles(directory=str(_UI_STATIC_PATH)), name="frontend-ui")
    logger.info("frontend.ui_mounted", path=str(_UI_STATIC_PATH))

# Удаляем дефолтный root endpoint от фабрики - ПОСЛЕ монтирования статики
# (он возвращает {"service": "core", "version": "1.0.0", "status": "running"})
# Заменим его на SPA-резерв ниже
for route in list(app.routes):
    if isinstance(route, Route) and route.path == "/":
        app.routes.remove(route)

_PLATFORM_PWA_ROUTE_PATHS = frozenset({"/manifest.json", "/sw.js", "/offline.html"})
for route in list(app.routes):
    if isinstance(route, Route) and route.path in _PLATFORM_PWA_ROUTE_PATHS:
        app.routes.remove(route)


@app.get("/api/health")
@app.get("/health")
async def health(di: Di):
    _ = di
    return build_health_payload(get_frontend_settings())


@app.api_route("/flow-session-share", methods=["GET", "HEAD"])
async def flow_ui_shared_session_page(request: Request, grant: str = "") -> Response:
    grant_id = grant.strip()
    if not grant_id:
        raise WsCommandError("not_found", "Share grant is required", error_code="not_found")
    if request.method.upper() == "HEAD":
        return Response(status_code=200, content=b"")
    return HTMLResponse(build_flow_ui_shared_session_html(grant_id=grant_id))


@app.api_route("/flow-embed-page", methods=["GET", "HEAD"])
async def flow_embed_page_host(request: Request, embed: str = "") -> Response:
    embed_id = embed.strip()
    if not embed_id:
        raise WsCommandError("not_found", "embed is required", error_code="not_found")
    if request.method.upper() == "HEAD":
        return Response(status_code=200, content=b"")
    return HTMLResponse(build_flow_embed_page_html(embed_id=embed_id))


@app.api_route("/l/{code}", methods=["GET", "HEAD"])
async def resolve_short_link(request: Request, di: Di, code: str):
    trimmed = code.strip()

    if request.method.upper() == "HEAD":
        row_head = await PlatformShortLink.get(trimmed)
        if row_head is not None and row_head.kind == SHORT_LINK_KIND_FLOW_PREVIEW_EMBED:
            now = utcnow()
            if row_head.expires_at <= now:
                raise WsCommandError(
                    "not_found", "Link not found or expired", error_code="not_found"
                )
            return Response(status_code=200, content=b"")
        target_head = await di.short_link_service.resolve_absolute_redirect_url(trimmed)
        if target_head is None:
            raise WsCommandError("not_found", "Link not found or expired", error_code="not_found")
        return Response(status_code=200, content=b"")

    row = await PlatformShortLink.delete_by_code_and_kind_returning(
        trimmed, SHORT_LINK_KIND_FLOW_PREVIEW_EMBED
    )
    if row is not None:
        now = utcnow()
        if row.expires_at <= now:
            raise WsCommandError("not_found", "Link not found or expired", error_code="not_found")
        payload = FlowPreviewEmbedPayload.model_validate(row.payload)
        loc_path = f"/flow-preview?h={quote(payload.handoff_id, safe='')}"
        return RedirectResponse(url=_short_link_redirect_location(loc_path), status_code=303)

    target = await di.short_link_service.resolve_absolute_redirect_url(trimmed)
    if target is None:
        raise WsCommandError("not_found", "Link not found or expired", error_code="not_found")
    return RedirectResponse(url=_short_link_redirect_location(target), status_code=303)


@app.api_route("/flow-preview", methods=["GET", "HEAD"])
async def flow_preview_guest_page(request: Request, di: Di, h: str = ""):
    handoff_id = (h or "").strip()
    if not handoff_id:
        if request.method.upper() == "HEAD":
            return Response(status_code=404, content=b"")
        return _flow_preview_unavailable_response(request)

    if request.method.upper() == "HEAD":
        exists = await peek_flow_preview_handoff(
            redis=di.redis_client,
            handoff_id=handoff_id,
        )
        if not exists:
            return Response(status_code=404, content=b"")
        return Response(status_code=200, content=b"")

    payload = await consume_flow_preview_handoff(
        redis=di.redis_client,
        handoff_id=handoff_id,
    )
    if payload is None:
        return _flow_preview_unavailable_response(request)

    jwt = payload.get("jwt")
    embed_id = payload.get("embed_id")
    flow_id = payload.get("flow_id")
    branch_id = payload.get("branch_id")
    assistant_title = payload.get("assistant_title")
    interface_locale = payload.get("interface_locale")
    company_id = payload.get("company_id")

    if not isinstance(jwt, str) or not jwt.strip():
        return _flow_preview_unavailable_response(request)
    if not isinstance(embed_id, str) or not embed_id.strip():
        return _flow_preview_unavailable_response(request)
    if not isinstance(flow_id, str) or not flow_id.strip():
        return _flow_preview_unavailable_response(request)
    if not isinstance(branch_id, str) or not branch_id.strip():
        return _flow_preview_unavailable_response(request)
    if not isinstance(company_id, str) or not company_id.strip():
        return _flow_preview_unavailable_response(request)

    if not isinstance(assistant_title, str) or not assistant_title.strip():
        assistant_title = flow_id.strip()
    else:
        assistant_title = assistant_title.strip()

    if not isinstance(interface_locale, str) or not interface_locale.strip():
        interface_locale = "auto"
    else:
        interface_locale = interface_locale.strip()

    page_origin = build_service_base_url(request).rstrip("/")
    flows_base_url = f"{page_origin}/flows"
    platform_ui_origin = page_origin
    # Только same-origin `/static/core/...`: страница на нашем домене; CDN-скрипт может быть иной сборки
    # и ломать нативный ESM (bare `@platform/*` без import map).
    script_url = f"{page_origin}/static/core/lib/embed-flow-ui/flow-ui-embed-autoload.js"

    html_out = build_flow_preview_guest_html(
        script_url=script_url,
        embed_id=embed_id.strip(),
        flow_id=flow_id.strip(),
        branch_id=branch_id.strip(),
        assistant_title=assistant_title,
        interface_locale=interface_locale,
        flows_base_url=flows_base_url,
        platform_ui_origin=platform_ui_origin,
        static_bearer=jwt.strip(),
        company_id=company_id.strip(),
    )
    return Response(content=html_out, media_type="text/html; charset=utf-8")


@app.get("/api/public/legal")
@app.get("/frontend/api/public/legal")
async def get_public_legal(request: Request, di: Di) -> JSONResponse:
    """Публичные юридические реквизиты для страниц policy/terms."""
    _ = di
    host = request.headers.get("host")
    if host is None or not str(host).strip():
        raise WsCommandError(
            "ws_invalid_payload", "Host header is required", error_code="ws_invalid_payload"
        )
    brand = resolve_brand(str(host).strip())
    return JSONResponse(content=brand.legal.model_dump())


_PWA_MANIFEST_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2] / "core" / "frontend" / "pwa" / "manifest.json"
)
_PWA_SW_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2] / "core" / "frontend" / "embed-dist" / "pwa" / "sw.js"
)
_PWA_OFFLINE_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2] / "core" / "frontend" / "pwa" / "offline.html"
)
_PWA_BRAND_PLACEHOLDER = "__PLATFORM_NAME__"


def _render_pwa_brand_template(template_path: Path, platform_name: str) -> str:
    return template_path.read_text(encoding="utf-8").replace(
        _PWA_BRAND_PLACEHOLDER,
        platform_name,
    )


@app.get("/manifest.json")
@app.get("/frontend/manifest.json")
async def get_pwa_manifest(request: Request, di: Di) -> JSONResponse:
    _ = di
    host = request.headers.get("host")
    if host is None or not str(host).strip():
        raise WsCommandError(
            "ws_invalid_payload", "Host header is required", error_code="ws_invalid_payload"
        )
    brand = resolve_brand(str(host).strip())
    manifest_payload: JsonObject = parse_json_object(
        _PWA_MANIFEST_TEMPLATE_PATH.read_text(encoding="utf-8"),
        "PWA manifest template",
    )
    manifest_payload["name"] = f"{brand.platform_name} - AI agents for business"
    manifest_payload["short_name"] = brand.platform_name
    manifest_payload["description"] = (
        f"Business automation platform: AI agents, knowledge base and NETWORKLE — {brand.platform_name}"
    )
    set_related_app(manifest_payload, request)
    return JSONResponse(content=manifest_payload)


@app.get("/sw.js")
@app.get("/frontend/sw.js")
async def get_pwa_service_worker(request: Request, di: Di) -> Response:
    _ = di
    host = request.headers.get("host")
    if host is None or not str(host).strip():
        raise WsCommandError(
            "ws_invalid_payload", "Host header is required", error_code="ws_invalid_payload"
        )
    brand = resolve_brand(str(host).strip())
    body = _render_pwa_brand_template(_PWA_SW_TEMPLATE_PATH, brand.platform_name)
    return Response(
        content=body,
        media_type="application/javascript",
        headers={
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-cache, no-store, must-revalidate",
        },
    )


@app.get("/offline.html")
@app.get("/frontend/offline.html")
async def get_pwa_offline_page(request: Request, di: Di) -> Response:
    _ = di
    host = request.headers.get("host")
    if host is None or not str(host).strip():
        raise WsCommandError(
            "ws_invalid_payload", "Host header is required", error_code="ws_invalid_payload"
        )
    brand = resolve_brand(str(host).strip())
    body = _render_pwa_brand_template(_PWA_OFFLINE_TEMPLATE_PATH, brand.platform_name)
    return Response(content=body, media_type="text/html; charset=utf-8")


# Публичная раздача сайта (robots/sitemap/llms/IndexNow, блог-статика, снапшоты,
# SPA-fallback) — последним, его catch-all `/{full_path:path}` должен быть крайним.
app.include_router(public_router)


if __name__ == "__main__":
    from apps.frontend.config import get_frontend_settings
    from core.app.server import serve

    serve("frontend", "apps.frontend.main:app", get_frontend_settings())
