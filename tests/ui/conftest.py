"""Фикстуры `*_ui`, персоны браузера и async Playwright (совместимо с pytest-asyncio)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Generator
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Browser, BrowserContext, Page, ViewportSize, async_playwright

from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.auth_worker_fixtures import (
    create_ui_e2e_company2_member_token,
    create_ui_e2e_company2_owner_token,
    create_ui_e2e_member_token,
    create_ui_e2e_owner_token,
)
from tests.ui.browser_auth import add_auth_token_cookie
from tests.ui.centrifugo_ws_proxy import ensure_centrifugo_ws_proxy
from tests.ui.doc_publication import PENDING_GUIDE, stage_guide
from tests.ui.e2e_worker import publish_ui_e2e_worker_env, ui_e2e_scope_headers
from tests.ui.harness import AppUI
from tests.ui.perf.collector import get_current_collector
from tests.ui.personas import ANONYMOUS_UI_USER, UiPersona, UiTestUser, ui_test_user_from_token
from tests.ui.scenario_doc import ScenarioRecorder
from tests.ui.subdomain_setup import ensure_ui_subdomain_mappings


@pytest_asyncio.fixture
async def native_window_slot() -> AsyncIterator[None]:
    """Reserve focus before the scenario deadline, including application restarts."""
    from tests.ui.desktop.native import native_window_lock

    async with native_window_lock():
        yield


_FORCE_LIGHT_THEME_INIT_SCRIPT = """
(() => {
    try {
        window.localStorage.setItem('platform:core:theme', 'light');
        // Ключ совпадает с DISMISS_KEY pwa-install-banner — баннер не показывается.
        window.localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');
    } catch (_) {}
    const root = document.documentElement;
    if (root) {
        root.removeAttribute('data-platform-theme-lock');
        root.setAttribute('data-theme', 'light');
    }
})();
"""


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _ui_e2e_worker_env() -> None:
    """Публикует UI_E2E_* env до AppUI.origin / cookie domains."""
    publish_ui_e2e_worker_env()


@pytest_asyncio.fixture(scope="session")
async def auth_token_system(frontend_di) -> str:
    """Owner worker-компании (имя фикстуры сохранено для совместимости с E2E)."""
    return await create_ui_e2e_owner_token(frontend_di)


@pytest_asyncio.fixture(scope="session")
async def auth_token_system_user2(frontend_di, auth_token_system: str) -> str:
    _ = auth_token_system
    return await create_ui_e2e_member_token(frontend_di)


@pytest_asyncio.fixture(scope="session")
async def auth_token_company2(frontend_di) -> str:
    return await create_ui_e2e_company2_owner_token(frontend_di)


@pytest_asyncio.fixture(scope="session")
async def auth_token_company2_user2(frontend_di, auth_token_company2: str) -> str:
    _ = auth_token_company2
    return await create_ui_e2e_company2_member_token(frontend_di)


@pytest.fixture
def scenario(request: pytest.FixtureRequest, tmp_path: Path) -> ScenarioRecorder:
    """Снимаем во временный каталог, оставляя опубликованную инструкцию доступной."""
    rec = ScenarioRecorder.from_pytest_node(request.node)
    stage_guide(request.node, tmp_path, rec)
    return rec


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    guide = item.stash.get(PENDING_GUIDE, None)
    if guide is not None and report.when == "call":
        guide.passed = report.passed
    return report


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> Generator[None, None, None]:
    # В частности, ошибка консоли в teardown desktop отменяет публикацию.
    yield
    guide = item.stash.get(PENDING_GUIDE, None)
    if guide is not None:
        guide.publish()


@pytest_asyncio.fixture(scope="session")
async def _browser_session() -> AsyncIterator[Browser]:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            channel="chromium",
            args=[
                # Fake media: Sync/LiveKit-звонки в E2E реально подключаются —
                # без флагов getUserMedia висит на permission-prompt в headless.
                "--use-fake-device-for-media-stream",
                "--use-fake-ui-for-media-stream",
                # CDPScreenshotNewSurface создаёт IOSurface+CVDisplayLink на
                # каждый page.screenshot — на macOS после нескольких снимков
                # display-ресурсы исчерпываются, браузер чисто завершается,
                # драйвер уходит, а ожидающие вызовы к странице висят вечно.
                "--disable-features=CDPScreenshotNewSurface",
            ],
        )
        yield browser
        await browser.close()


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _ui_e2e_identities_ready(
    auth_token_system: str,
    auth_token_system_user2: str,
    auth_token_company2: str,
    auth_token_company2_user2: str,
) -> None:
    """Один раз на worker: компании ui_e2e_gwN / _c2 и четыре пользователя."""


@pytest_asyncio.fixture(scope="session")
async def _ui_subdomain_mappings(
    frontend_di,
    auth_token_system: str,
    auth_token_company2: str,
) -> None:
    """Субдомены worker-компаний для Lit-SPA с frontend-контекстом."""
    _ = auth_token_system, auth_token_company2
    await ensure_ui_subdomain_mappings(frontend_di)


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _ui_e2e_company_resources(
    _ui_e2e_identities_ready: None,
    _ui_subdomain_mappings: None,
    flows_service,
    taskiq_worker,
    crm_service,
    di,
    crm_di,
) -> None:
    """Public flows/tools/Lara + CRM types для worker-компаний (не shared system)."""
    _ = flows_service, taskiq_worker, crm_service
    from apps.flows.src.tasks.company_init_tasks import init_company_resources
    from tests.sync.api._helpers import _temporary_company_context
    from tests.ui.e2e_worker import (
        ui_e2e_company2_id,
        ui_e2e_company_id,
        ui_e2e_subdomain,
        ui_e2e_subdomain_company2,
    )

    for company_id, subdomain in (
        (ui_e2e_company_id(), ui_e2e_subdomain()),
        (ui_e2e_company2_id(), ui_e2e_subdomain_company2()),
    ):
        with _temporary_company_context(company_id, subdomain=subdomain):
            await crm_di.company_init_service.initialize_company(company_id)
        init_result = await init_company_resources(
            company_id=company_id,
            company_name=f"UI E2E {company_id}",
            subdomain=subdomain,
            di=di,
        )
        if init_result.get("status") != "completed":
            raise AssertionError(
                f"init_company_resources failed for {company_id}: {init_result}"
            )


async def _open_browser_context(
    browser: Browser,
    *,
    with_test_scope: bool = True,
    mobile: bool = False,
) -> BrowserContext:
    # Документационные скриншоты снимаем в том же кадре, что и marketing shots:
    # 1440×900 @2x → PNG 2880×1800 (tests/ui/shots/conftest.py).
    context = await browser.new_context(
        color_scheme="light",
        viewport=ViewportSize(width=390, height=844) if mobile else ViewportSize(width=1440, height=900),
        device_scale_factor=2,
        is_mobile=mobile,
        has_touch=mobile,
        # У анонимных embed-виджетов заголовок вызывает лишний CORS preflight.
        extra_http_headers=ui_e2e_scope_headers() if with_test_scope else None,
    )
    await ensure_centrifugo_ws_proxy()
    await context.add_init_script(_FORCE_LIGHT_THEME_INIT_SCRIPT)
    # Office share / copy link; без grant headless clipboard.writeText падает.
    # camera/microphone — звонки Sync (fake device подключён на уровне браузера).
    await context.grant_permissions(
        ["clipboard-read", "clipboard-write", "camera", "microphone"]
    )
    collector = get_current_collector()
    if collector is not None:
        await collector.attach_to_context(context)
    return context


async def _close_browser_context(context: BrowserContext) -> None:
    collector = get_current_collector()
    if collector is not None:
        await collector.capture_context(context)
    await context.close()


@pytest_asyncio.fixture
async def page(_browser_session: Browser) -> AsyncIterator[Page]:
    """Браузер без cookie — редирект на логин / embed host без X-Test-Scope."""
    context = await _open_browser_context(_browser_session, with_test_scope=False)
    p = await context.new_page()
    yield p
    await _close_browser_context(context)


@pytest_asyncio.fixture
async def ui_page_anonymous(page: Page) -> Page:
    """Явное имя для неаутентифицированного контекста (то же, что `page`)."""
    return page


async def _authenticated_page(browser: Browser, token: str, *, mobile: bool = False) -> tuple[Page, BrowserContext]:
    context = await _open_browser_context(browser, mobile=mobile)
    await add_auth_token_cookie(context, token)
    page = await context.new_page()
    return page, context


@pytest_asyncio.fixture
async def ui_mobile_page(_browser_session: Browser, auth_token_system: str) -> AsyncIterator[Page]:
    """Телефон с touch-событиями и обработкой viewport из HTML приложения."""
    page, ctx = await _authenticated_page(_browser_session, auth_token_system, mobile=True)
    try:
        yield page
    finally:
        await _close_browser_context(ctx)


@pytest_asyncio.fixture
async def ui_page_system(_browser_session: Browser, auth_token_system: str) -> AsyncIterator[Page]:
    page, ctx = await _authenticated_page(_browser_session, auth_token_system)
    yield page
    await _close_browser_context(ctx)


@pytest_asyncio.fixture
async def ui_page_system_member(_browser_session: Browser, auth_token_system_user2: str) -> AsyncIterator[Page]:
    page, ctx = await _authenticated_page(_browser_session, auth_token_system_user2)
    yield page
    await _close_browser_context(ctx)


@pytest_asyncio.fixture
async def ui_page_company2(_browser_session: Browser, auth_token_company2: str) -> AsyncIterator[Page]:
    page, ctx = await _authenticated_page(_browser_session, auth_token_company2)
    yield page
    await _close_browser_context(ctx)


@pytest_asyncio.fixture
async def ui_page_company2_member(_browser_session: Browser, auth_token_company2_user2: str) -> AsyncIterator[Page]:
    page, ctx = await _authenticated_page(_browser_session, auth_token_company2_user2)
    yield page
    await _close_browser_context(ctx)


@pytest_asyncio.fixture
async def ui_authenticated_page_factory(
    _browser_session: Browser,
) -> AsyncIterator[Callable[[str], Awaitable[Page]]]:
    """Фабрика аутентифицированных страниц для ad-hoc пользователей.

    Кросс-компанейские сценарии создают User в рантайме — готовых token-фикстур
    для них нет. Каждая страница живёт в собственном контексте браузера;
    контексты закрываются на teardown фабрики.
    """
    contexts: list[BrowserContext] = []

    async def make_page(token: str) -> Page:
        page, context = await _authenticated_page(_browser_session, token)
        contexts.append(context)
        return page

    yield make_page
    for context in contexts:
        await _close_browser_context(context)


@pytest_asyncio.fixture
async def ui_user_system(auth_token_system: str) -> UiTestUser:
    return ui_test_user_from_token(UiPersona.SYSTEM_OWNER, auth_token_system)


@pytest_asyncio.fixture
async def ui_user_system_member(auth_token_system_user2: str) -> UiTestUser:
    return ui_test_user_from_token(UiPersona.SYSTEM_MEMBER, auth_token_system_user2)


@pytest_asyncio.fixture
async def ui_user_company2(auth_token_company2: str) -> UiTestUser:
    return ui_test_user_from_token(UiPersona.COMPANY2_OWNER, auth_token_company2)


@pytest_asyncio.fixture
async def ui_user_company2_member(auth_token_company2_user2: str) -> UiTestUser:
    return ui_test_user_from_token(UiPersona.COMPANY2_MEMBER, auth_token_company2_user2)


@pytest_asyncio.fixture
async def ui_user_anonymous() -> UiTestUser:
    return ANONYMOUS_UI_USER


@pytest_asyncio.fixture
async def sync_ui(
    sync_service,
    sync_worker,
    _ui_subdomain_mappings,
    _ui_e2e_company_resources,
) -> AppUI:
    _ = sync_service, sync_worker, _ui_subdomain_mappings, _ui_e2e_company_resources
    return AppUI(SERVICE_UI_REGISTRY["sync"])


@pytest_asyncio.fixture
async def crm_ui(
    crm_service,
    rag_service,
    _ui_subdomain_mappings,
    _ui_e2e_company_resources,
) -> AppUI:
    _ = crm_service, rag_service, _ui_subdomain_mappings, _ui_e2e_company_resources
    return AppUI(SERVICE_UI_REGISTRY["crm"])


@pytest_asyncio.fixture
async def rag_ui(rag_service, _ui_subdomain_mappings, _ui_e2e_company_resources) -> AppUI:
    _ = rag_service, _ui_subdomain_mappings, _ui_e2e_company_resources
    return AppUI(SERVICE_UI_REGISTRY["rag"])


@pytest_asyncio.fixture
async def flows_ui(flows_service, _ui_e2e_company_resources) -> AppUI:
    _ = flows_service, _ui_e2e_company_resources
    return AppUI(SERVICE_UI_REGISTRY["flows"])


@pytest_asyncio.fixture
async def frontend_ui(frontend_service, _ui_e2e_company_resources) -> AppUI:
    _ = frontend_service, _ui_e2e_company_resources
    return AppUI(SERVICE_UI_REGISTRY["frontend"])


@pytest_asyncio.fixture
async def office_ui(
    office_service,
    _ui_subdomain_mappings,
    _ui_e2e_company_resources,
) -> AppUI:
    _ = office_service, _ui_subdomain_mappings, _ui_e2e_company_resources
    return AppUI(SERVICE_UI_REGISTRY["office"])


@pytest_asyncio.fixture
async def worktracker_ui(
    worktracker_http_service,
    flows_service,
    _ui_subdomain_mappings,
) -> AppUI:
    _ = worktracker_http_service, flows_service, _ui_subdomain_mappings
    return AppUI(SERVICE_UI_REGISTRY["worktracker"])


@pytest_asyncio.fixture
async def wiki_ui(
    wiki_service_http,
    _ui_subdomain_mappings,
    _ui_e2e_company_resources,
) -> AppUI:
    _ = wiki_service_http, _ui_subdomain_mappings, _ui_e2e_company_resources
    return AppUI(SERVICE_UI_REGISTRY["wiki"])


@pytest_asyncio.fixture
async def litserve_ui(provider_litserve_service) -> AppUI:
    _ = provider_litserve_service
    return AppUI(SERVICE_UI_REGISTRY["litserve"])


@pytest_asyncio.fixture
async def shop_ui(shop_service, shop_worker, _ui_subdomain_mappings) -> AppUI:
    _ = shop_service, shop_worker, _ui_subdomain_mappings
    return AppUI(SERVICE_UI_REGISTRY["shop"])


@pytest_asyncio.fixture
async def stock_ui(
    stock_service,
    _ui_e2e_company_resources,
) -> AppUI:
    """Stock UI: компания worker'а инициализирована (виртуальные локации + ЕИ).

    Продовый `company_init_new_company` фан-аутит на
    ``POST /stock/api/v1/internal/company/init`` — здесь зеркалим тем же
    контрактом, иначе ``warehouses/create`` отвечает ``company_not_initialized``.
    """
    _ = stock_service, _ui_e2e_company_resources
    import asyncio

    from httpx2 import AsyncClient, ConnectError

    from core.internal_context_headers import build_internal_context_headers
    from tests.ui.e2e_worker import ui_e2e_company_id, ui_e2e_worker_id

    company_id = ui_e2e_company_id()
    headers = build_internal_context_headers(
        company_id=company_id,
        user_id=f"ui_owner_{ui_e2e_worker_id()}",
    )
    # Под -n4 сток-сервис может временно не принимать соединения на пике
    # (backlog сокета, старт воркеров) — init идемпотентен, повторяем.
    resp = None
    async with AsyncClient(base_url="http://localhost:9026", timeout=30.0) as client:
        for _ in range(3):
            try:
                resp = await client.post(
                    "/stock/api/v1/internal/company/init",
                    json={"company_id": company_id},
                    headers=headers,
                )
                break
            except ConnectError:
                await asyncio.sleep(1)
    assert resp is not None and resp.status_code == 200, resp.text if resp else "connect"
    return AppUI(SERVICE_UI_REGISTRY["stock"])


@pytest_asyncio.fixture
async def hitl_demo_ready(
    flows_service,
    worktracker_http_service,
    flows_ui: AppUI,
    auth_token_system: str,
    system_user_id: str,
    _ui_e2e_company_resources: None,
) -> str:
    """Демо-очередь example_hitl и участник owner worker-компании для HITL E2E."""
    _ = flows_service, worktracker_http_service, _ui_e2e_company_resources
    from tests.ui.e2e.hitl_e2e_bridge import hitl_ensure_demo_queue_member

    return await hitl_ensure_demo_queue_member(
        flows_ui.origin,
        auth_token_system,
        system_user_id,
    )
