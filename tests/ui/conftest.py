"""Фикстуры `*_ui`, персоны браузера и async Playwright (совместимо с pytest-asyncio)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Generator
from contextlib import AsyncExitStack
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Page

# Register the same issuers locally so pytest keeps distinct session caches for
# UI and backend. Overriding accounts alone would reuse the first tenant's token.
from apps.flows.di import FlowsDi
from apps.frontend.di import FrontendDi
from apps.networkle.di import NetworkleDi
from scripts.testing.resources import ui_resource
from tests.fixtures.auth import (
    AccountCompany,
    Accounts,
    issue_auth_token_company2,
    issue_auth_token_company2_user2,
    issue_auth_token_system_user2,
    temporary_company_context,
)
from tests.fixtures.chromium import Browsers
from tests.fixtures.networkle_test_setup import networkle_workspace
from tests.fixtures.shared_setup import exclusive_slot
from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.auth_worker_fixtures import worker_accounts
from tests.ui.doc_publication import PENDING_GUIDE, stage_guide
from tests.ui.e2e_worker import bind_ui_scope, publish_ui_e2e_worker_env
from tests.ui.harness import AppUI
from tests.ui.pages import Pages
from tests.ui.personas import ANONYMOUS_UI_USER, UiPersona, UiTestUser, ui_test_user_from_token
from tests.ui.scenario_doc import ScenarioRecorder

__all__ = [
    "issue_auth_token_company2", "issue_auth_token_company2_user2",
    "issue_auth_token_system_user2",
]


@pytest.fixture(autouse=True)
def platform_test_scope(request: pytest.FixtureRequest) -> Generator[str, None, None]:
    with bind_ui_scope(network=request.node.get_closest_marker("network") is not None) as scope:
        yield scope


@pytest_asyncio.fixture
async def native_window_slot() -> AsyncIterator[None]:
    """Reserve focus before the scenario deadline, including application restarts."""
    async with exclusive_slot("desktop-e2e"):
        yield


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _ui_e2e_worker_env() -> None:
    """Публикует UI_E2E_* env до AppUI.origin / cookie domains."""
    publish_ui_e2e_worker_env()


@pytest.fixture(scope="session")
def accounts(_ui_e2e_worker_env: None) -> Accounts:
    """Only the worker identity changes. Membership and session creation are shared."""
    return worker_accounts()


@pytest_asyncio.fixture(scope="session")
async def auth_token_system(frontend_di: FrontendDi, accounts: Accounts) -> str:
    return (await accounts.primary.owner(frontend_di)).token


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
async def _primary_workspace(
    accounts: Accounts, auth_token_system: str, networkle_di: NetworkleDi, networkle_service: None,
) -> AccountCompany:
    _ = auth_token_system, networkle_service
    return await networkle_workspace(accounts.primary.company, networkle_di)


@pytest_asyncio.fixture(scope="session")
async def _secondary_workspace(
    accounts: Accounts, auth_token_company2: str, networkle_di: NetworkleDi, networkle_service: None,
) -> AccountCompany:
    _ = auth_token_company2, networkle_service
    return await networkle_workspace(accounts.secondary.company, networkle_di)


async def _seed_flows(company: AccountCompany, di: FlowsDi) -> None:
    from apps.flows.src.tasks.company_init_tasks import init_company_resources

    if not company.subdomain:
        raise ValueError("UI accounts require a subdomain")
    with temporary_company_context(company.company_id, subdomain=company.subdomain):
        result = await init_company_resources(
            company_id=company.company_id, company_name=company.name, subdomain=company.subdomain, di=di,
        )
    if result.get("status") != "completed":
        raise AssertionError(f"init_company_resources failed for {company.company_id}: {result}")


@pytest_asyncio.fixture(scope="session")
async def _ui_e2e_company_resources(_primary_workspace: AccountCompany, taskiq_worker: None, di: FlowsDi) -> None:
    _ = taskiq_worker
    await _seed_flows(_primary_workspace, di)


@pytest_asyncio.fixture(scope="session")
async def _ui_secondary_resources(_secondary_workspace: AccountCompany, taskiq_worker: None, di: FlowsDi) -> None:
    _ = taskiq_worker
    await _seed_flows(_secondary_workspace, di)


@pytest_asyncio.fixture(scope="session")
async def ui_gateway() -> str:
    return await ui_resource("centrifugo")


@pytest_asyncio.fixture(scope="session")
async def no_media_browser(browsers: Browsers, ui_gateway: str) -> Browser:
    _ = ui_gateway
    return await browsers.get("chromium-no-media")


@pytest_asyncio.fixture
async def pages(_browser_session: Browser, ui_gateway: str) -> AsyncIterator[Pages]:
    _ = ui_gateway
    async with AsyncExitStack() as lifetime:
        yield Pages(_browser_session, lifetime)


@pytest_asyncio.fixture
async def page(pages: Pages) -> Page:
    return await pages.anonymous()


@pytest.fixture
def ui_page_anonymous(page: Page) -> Page:
    """Explicit anonymous persona when an authenticated page is also open."""
    return page


@pytest.fixture
def ui_authenticated_page_factory(pages: Pages) -> Callable[..., Awaitable[Page]]:
    return pages.authenticated


@pytest_asyncio.fixture
async def ui_mobile_page(ui_authenticated_page_factory: Callable[..., Awaitable[Page]], auth_token_system: str) -> Page:
    return await ui_authenticated_page_factory(auth_token_system, mobile=True)


@pytest_asyncio.fixture
async def ui_page_system(
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]], auth_token_system: str,
) -> Page:
    return await ui_authenticated_page_factory(auth_token_system)


@pytest_asyncio.fixture
async def ui_page_system_member(
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]], auth_token_system_user2: str,
) -> Page:
    return await ui_authenticated_page_factory(auth_token_system_user2)


@pytest_asyncio.fixture
async def ui_page_company2(
    _secondary_workspace: AccountCompany,
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]], auth_token_company2: str,
) -> Page:
    return await ui_authenticated_page_factory(auth_token_company2)


@pytest_asyncio.fixture
async def ui_page_company2_member(
    _secondary_workspace: AccountCompany,
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]], auth_token_company2_user2: str,
) -> Page:
    return await ui_authenticated_page_factory(auth_token_company2_user2)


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


@pytest.fixture(scope="session")
def sync_ui(sync_service: None, sync_worker: None, _primary_workspace: AccountCompany) -> AppUI:
    _ = sync_service, sync_worker, _primary_workspace
    return AppUI(SERVICE_UI_REGISTRY["sync"])


@pytest.fixture(scope="session")
def networkle_ui(_primary_workspace: AccountCompany) -> AppUI:
    _ = _primary_workspace
    return AppUI(SERVICE_UI_REGISTRY["networkle"])


@pytest.fixture(scope="session")
def rag_ui(rag_service: None, _primary_workspace: AccountCompany) -> AppUI:
    _ = rag_service, _primary_workspace
    return AppUI(SERVICE_UI_REGISTRY["rag"])


@pytest.fixture(scope="session")
def flows_shell(flows_service: None) -> AppUI:
    """Flows without the demo catalog for isolated graphs and anonymous embed."""
    return AppUI(SERVICE_UI_REGISTRY["flows"])


@pytest.fixture(scope="session")
def flows_ui(flows_shell: AppUI, _ui_e2e_company_resources: None) -> AppUI:
    return flows_shell


@pytest.fixture(scope="session")
def frontend_shell(frontend_service: None, auth_token_system: str) -> AppUI:
    """Entry point for login and updater checks before company data is ready."""
    _ = frontend_service, auth_token_system
    return AppUI(SERVICE_UI_REGISTRY["frontend"])


@pytest.fixture(scope="session")
def frontend_ui(frontend_shell: AppUI, _primary_workspace: AccountCompany) -> AppUI:
    _ = _primary_workspace
    return frontend_shell


@pytest.fixture(scope="session")
def office_ui(office_service: None, _primary_workspace: AccountCompany) -> AppUI:
    _ = office_service, _primary_workspace
    return AppUI(SERVICE_UI_REGISTRY["office"])


@pytest.fixture(scope="session")
def worktracker_ui(worktracker_http_service: None, _primary_workspace: AccountCompany) -> AppUI:
    _ = worktracker_http_service, _primary_workspace
    return AppUI(SERVICE_UI_REGISTRY["worktracker"])


@pytest.fixture(scope="session")
def wiki_ui(wiki_service_http: None, _primary_workspace: AccountCompany) -> AppUI:
    _ = wiki_service_http, _primary_workspace
    return AppUI(SERVICE_UI_REGISTRY["wiki"])


@pytest.fixture(scope="session")
def litserve_ui(provider_litserve_service: None) -> AppUI:
    _ = provider_litserve_service
    return AppUI(SERVICE_UI_REGISTRY["litserve"])


@pytest.fixture(scope="session")
def shop_ui(shop_service: None, shop_worker: None, auth_token_system: str) -> AppUI:
    _ = shop_service, shop_worker, auth_token_system
    return AppUI(SERVICE_UI_REGISTRY["shop"])


@pytest_asyncio.fixture(scope="session")
async def stock_ui(
    stock_service: None, _primary_workspace: AccountCompany, accounts: Accounts, networkle_di: NetworkleDi,
) -> AppUI:
    from apps.idle.tasks.company_init_tasks import initialize_company_stock

    _ = stock_service
    _ = await initialize_company_stock(
        networkle_di.service_client,
        company_id=_primary_workspace.company_id,
        owner_user_id=accounts.primary.owner_id,
    )
    return AppUI(SERVICE_UI_REGISTRY["stock"])


@pytest_asyncio.fixture
async def hitl_demo_ready(
    worktracker_http_service,
    flows_ui: AppUI,
    auth_token_system: str,
    system_user_id: str,
) -> str:
    """Демо-очередь example_hitl и участник owner worker-компании для HITL E2E."""
    _ = worktracker_http_service
    from tests.ui.e2e.hitl_e2e_bridge import hitl_ensure_demo_queue_member

    return await hitl_ensure_demo_queue_member(
        flows_ui.origin,
        auth_token_system,
        system_user_id,
    )
