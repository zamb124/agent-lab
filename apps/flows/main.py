"""
Точка входа FastAPI для сервиса flows.
"""

import asyncio
import importlib
from collections.abc import AsyncIterator
from pathlib import Path

from core.config.loader import load_merged_config
from core.config.models import LoggingConfig
from core.logging.setup import setup_logging
from core.types import require_json_object

_FLOWS_BOOTSTRAP_MERGED = load_merged_config(service_name="flows", silent=True)
setup_logging(
    "flows",
    LoggingConfig.model_validate(
        require_json_object(_FLOWS_BOOTSTRAP_MERGED.get("logging") or {}, "logging")
    ),
)

from fastapi import Request  # noqa: E402
from fastapi.responses import HTMLResponse, RedirectResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from starlette.middleware.sessions import SessionMiddleware  # noqa: E402

from apps.flows.config import FlowSettings, get_settings  # noqa: E402
from apps.flows.di import Di, FlowsDi, bind_browser_preview_sessions  # noqa: E402
from apps.flows.realtime.command_router import FLOWS_OPERATIONS  # noqa: E402
from apps.flows.realtime.tool_runtime_operations import AuthorizedTool, execute_graph_tool  # noqa: E402
from apps.flows.src.api import a2a_router  # noqa: E402
from apps.flows.src.api.mcp_transport import McpTransport  # noqa: E402
from apps.flows.src.api.v1 import api_v1_router  # noqa: E402
from apps.flows.src.api.v1.agent_mcp import router as agent_mcp_router  # noqa: E402
from apps.flows.src.api.v1.llm_proxy import router as llm_proxy_router  # noqa: E402
from apps.flows.src.llm_proxy import proxy as llm_proxy  # noqa: E402
from apps.flows.src.middleware.embed_dynamic_cors import EmbedDynamicCorsMiddleware  # noqa: E402
from apps.flows.src.models.flow_dispatch import FlowRun  # noqa: E402
from apps.flows.src.services.flow_access_service import FlowAccessService  # noqa: E402
from apps.flows.src.services.flow_factory import FlowFactory  # noqa: E402
from apps.flows.src.services.landing_bundle_dev_sync import (  # noqa: E402
    sync_landing_public_demo_flows_from_bundles,
)
from apps.flows.src.tasks.dispatch import enqueue_continuation  # noqa: E402
from apps.flows.src.tools.authz_gate import bound_tool_authz_gate  # noqa: E402
from apps.flows.src.triggers.dev_polling import start_dev_polling, stop_dev_polling  # noqa: E402
from core.a2a.client_tools import LINNEX_AGENT_WEBVIEW_ORIGINS  # noqa: E402
from core.api.integrations import FlowResumeContext, set_flow_resume_handler  # noqa: E402
from core.app import create_service_app  # noqa: E402
from core.app.spa import mount_core_frontend, resolve_ui_static_dir  # noqa: E402
from core.capabilities import CapabilityCallResponse  # noqa: E402
from core.capabilities.operations import admitted_operation  # noqa: E402
from core.clients.redis_client import RedisClient  # noqa: E402
from core.config.testing import is_testing  # noqa: E402
from core.di import recipe  # noqa: E402
from core.files.reader.lifecycle import configure_file_reader  # noqa: E402
from core.files.service import FilesService  # noqa: E402
from core.frontend.mobile_discovery import page_html  # noqa: E402
from core.logging import get_logger  # noqa: E402
from core.models.context_models import Context  # noqa: E402
from core.office.ai_settings import ONLYOFFICE_AI_BROWSER_CORS_ORIGINS  # noqa: E402
from core.websocket import WsCommandError  # noqa: E402

# side-effect: register platform event catalog types
_ = importlib.import_module("apps.flows.src.events")

logger = get_logger(__name__)

# CORS для A2A/embed с другого порта (NETWORKLE :8003 → flows :8001): credentials несовместимы с Allow-Origin: *.
_FLOWS_DEV_CORS_ORIGIN_REGEX = (
    r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
    r"|"
    r"^https?://([a-z0-9-]+\.)*lvh\.me(:\d+)?$"
)


async def boot_flows(
    settings: FlowSettings,
    files_service: FilesService,
    redis_client: RedisClient,
    flow_access_service: FlowAccessService,
    flow_factory: FlowFactory,
) -> AsyncIterator[None]:
    """Логика при старте сервиса flows."""
    async def _flow_resume_via_taskiq(resume: FlowResumeContext, content: str) -> None:
        _ = await enqueue_continuation(FlowRun(
            flow_id=resume.flow_id,
            session_id=resume.session_id,
            content=content,
            branch_id=resume.branch_id,
            channel=resume.channel,
            task_id=resume.task_id,
            context_id=resume.context_id,
            is_resume=True,
            context=Context.from_dict(resume.context_data),
            trace_context=resume.trace_context,
            background_kind="flow_resume",
        ))

    set_flow_resume_handler(_flow_resume_via_taskiq)

    # Подключаемся к Redis с retry
    logger.info("flows.connecting.redis")
    max_startup_retries = 5
    for attempt in range(max_startup_retries):
        try:
            await redis_client.connect()
            logger.info("flows.redis.connected")
            break
        except Exception as e:
            if attempt < max_startup_retries - 1:
                wait = 1 << attempt
                logger.warning(
                    "flows.startup.redis_retry",
                    attempt=attempt + 1,
                    wait_seconds=wait,
                    error=str(e),
                )
                await asyncio.sleep(wait)
            else:
                logger.error("flows.failed.connect.redis.startup")
                raise

    if settings.server.env == "development" and not is_testing():
        await sync_landing_public_demo_flows_from_bundles(
            flow_access_service, settings, files_service
        )

    # Production/dev system bootstrap: idle_worker → POST /internal/company/init → flows_worker.
    # Тяжёлый company/MCP init в HTTP-процессе flows запрещён (healthcheck + ownership).
    # Каталог и системные данные в тест-контуре сеет один процесс —
    # scripts.testing.service_seed в stack up. Воркеры сами не сеют.

    # Telegram Dev Polling (только в development)
    if settings.server.env == "development" and not is_testing():
        await start_dev_polling(flow_factory)
        logger.info("flows.telegram.dev.polling")
    yield
    try:
        await stop_dev_polling()
    except Exception as e:
        logger.warning("flows.shutdown.dev_polling_stop_failed", error=str(e))


_flow_settings = FlowSettings.model_validate(_FLOWS_BOOTSTRAP_MERGED)
_flows_brand = _flow_settings.platform_brands[_flow_settings.primary_platform_domain]
_cors_regex = _flow_settings.cors_allow_origin_regex
if "*" in _flow_settings.cors_allow_origins:
    raise ValueError("flows.cors_allow_origins cannot contain '*' for embed/A2A")
if _cors_regex is None and _flow_settings.server.debug and not is_testing():
    _cors_regex = _FLOWS_DEV_CORS_ORIGIN_REGEX

# OnlyOffice AI plugin (CDN/DS) → browser fetch на /llm; без этих Origin UI: «Ошибка: [provider]».
_flows_cors_origins = list(
    dict.fromkeys(
        [
            *_flow_settings.cors_allow_origins,
            *ONLYOFFICE_AI_BROWSER_CORS_ORIGINS,
            *LINNEX_AGENT_WEBVIEW_ORIGINS,
        ]
    )
)

_UI_PATH = Path(__file__).parent / "ui"
_UI_STATIC_PATH = resolve_ui_static_dir(_UI_PATH)

app = create_service_app(
    "flows",
    FlowSettings,
    FlowsDi,
    database="flows_url",
    operations=FLOWS_OPERATIONS,
    lifecycle=(bind_browser_preview_sessions, recipe(bound_tool_authz_gate), recipe(configure_file_reader), recipe(boot_flows)),
    services_spa_index=_UI_STATIC_PATH / "index.html",
    pages_routers=[agent_mcp_router],
    routers=[
        api_v1_router,
        a2a_router,
        llm_proxy_router,
    ],
    extra_middlewares=[
        (
            SessionMiddleware,
            {
                "secret_key": _flow_settings.auth.jwt_secret_key
                or "dev-secret-key-change-in-production",
                "session_cookie": "platform_session",
                "same_site": "lax",
                "https_only": False,
            },
        ),
    ],
    outer_middlewares=[
        (McpTransport, {}),
        *([(EmbedDynamicCorsMiddleware, {})] if _flow_settings.dynamic_embed_cors_enabled else []),
    ],
    extra_exception_handlers=llm_proxy.LLM_PROXY_EXCEPTION_HANDLERS,
    cors_origins=_flows_cors_origins,
    cors_allow_origin_regex=_cors_regex,
    api_version="v1",
    title=f"{_flows_brand.flows_product_label} API",
    description="Сервис flows: конфигурации, runtime и A2A",
    version="2.0.0",
)

# Core frontend — раньше общего /static: иначе Mount("/static") забирает /static/core/... и ищет
# core/... внутри apps/flows/static (404 на tokens.css, import map и т.д.).
@app.post("/flows/api/internal/capabilities", include_in_schema=False)
async def perform_operation(body: Request, di: Di) -> CapabilityCallResponse | AuthorizedTool:
    command = await admitted_operation(body, di.redis_client, di.authz_service, "flows")
    return await execute_graph_tool(command.request, di, apply=command.operation == "flows.apply")


mount_core_frontend(app)

# Статические файлы для чата (остальное под /static, кроме уже смонтированного /static/core)
static_path = Path(__file__).parent / "static"
demo_cards_path = static_path / "demo_cards"
if demo_cards_path.is_dir():
    app.mount(
        "/flows/demo_cards",
        StaticFiles(directory=demo_cards_path),
        name="flows_demo_cards",
    )
if static_path.exists():
    app.mount("/static", StaticFiles(directory=static_path), name="static")

# UI - статические файлы (ui-dist/ после `npm run build:ui`, иначе ui/)
if _UI_STATIC_PATH.exists():
    app.mount("/flows/static", StaticFiles(directory=_UI_STATIC_PATH), name="ui_static")


_INDEX_HTML = (_UI_STATIC_PATH / "index.html").read_text(encoding="utf-8") if _UI_STATIC_PATH.exists() else ""


@app.get("/")
async def root():
    """Корневой запрос — редирект на SPA."""
    return RedirectResponse(url="/flows", status_code=302)


@app.get("/flows", response_class=HTMLResponse)
@app.get("/flows/", response_class=HTMLResponse)
async def ui_spa_flows_root(request: Request, di: Di):
    """SPA: корень приложения (маршрут list с path '")."""
    return HTMLResponse(content=await page_html(request, di.redis_client, _INDEX_HTML))


@app.get("/flows/{flow_id}", response_class=HTMLResponse)
@app.get("/flows/{flow_id}/{rest:path}", response_class=HTMLResponse)
async def ui_spa_flow(request: Request, di: Di, flow_id: str, rest: str = ""):
    """SPA: flow_chat / flow_editor и вложенные client-маршруты."""
    _ = rest
    if flow_id in ("api", "static", "ws"):
        raise WsCommandError("not_found", "Not Found", error_code="not_found")
    return HTMLResponse(content=await page_html(request, di.redis_client, _INDEX_HTML))


if __name__ == "__main__":
    from core.app.server import serve

    serve("flows", "apps.flows.main:app", get_settings())
