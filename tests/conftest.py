"""
Фикстуры для тестов platform.

ПРАВИЛО: Мок только LLM. Все остальное - реальные объекты.
Tools автоматически работают в mock режиме (TESTING=true).
Стендом и TaskIQ управляет scripts.testing.stack.

Фикстуры сервисов и клиентов загружаются из tests/fixtures/ через pytest_plugins.
"""

import os

from scripts.testing.paths import RUN_DIR
from tests.fixtures.billing import make_test_billing_service
from tests.fixtures.test_database_env import TEST_DATABASE_ENV, configure_test_process

os.environ.setdefault("LOGGING__LEVEL", "WARNING")

import asyncio
import sys
import uuid
from collections.abc import AsyncIterator, Generator
from typing import TYPE_CHECKING, Any, List

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient

if TYPE_CHECKING:
    from tests.fixtures.service_processes import ServiceProcesses
    from tests.fixtures.shared_setup import SharedSetup


# Four independent lane transactions must be able to enter their bodies together.
# Keep the smaller per-service budget for the many Granian and TaskIQ processes.
os.environ.setdefault("DATABASE__POOL_MAX_CONNECTIONS", "4")
configure_test_process()

pytest_plugins = [
    "tests.hang_guard",
    "tests.fixtures.shared_setup",
    "tests.scheduling",
    "tests.fixtures.services",
    "tests.fixtures.workers",
    "tests.fixtures.memory_banks",
    "tests.fixtures.service_processes",
    "tests.fixtures.chromium",
    "tests.fixtures.auth",
    "tests.fixtures.clients",
    "tests.frontend.api.tinkoff_live",
    "tests.fixtures.push",
    "tests.fixtures.s3",
    "tests.fixtures.mcp_modes_stub",
    "tests.fixtures.mcp_registry_stub",
    "tests.fixtures.embed_e2e",
    "tests.fixtures.flows_chat_e2e",
    "tests.fixtures.emulators",
    "tests.fixtures.openai_emulator",
    "tests.fixtures.google_api_emulator.handle",
    "tests.fixtures.phone_verification_emulator.handle",
    "tests.fixtures.platform_events",
    "tests.fixtures.wiki",
    "tests.fixtures.stock",
    "tests.fixtures.shop",
    "tests.fixtures.geo_directory",
    "tests.fixtures.datasources",
    "tests.fixtures.search_platform",
    "tests.fixtures.sandbox",
    "tests.flows.fixtures.editor",
    "tests.fixtures.openfga",
    "tests.fixtures.platform_redis_stores",
    "tests.profiling.plugin",
    "tests.timing.plugin",
    "tests.fixtures.file_reader",
    "tests.core.mail.live.personal_conftest",
]

if sys.platform == "darwin":
    _brew_path = "/opt/homebrew/bin"
    if _brew_path not in os.environ.get("PATH", ""):
        os.environ["PATH"] = f"{_brew_path}:{os.environ.get('PATH', '')}"
os.environ.setdefault("GEOCODING__ENABLED", "false")

import core.config.base  # noqa: E402

core.config.base._settings_instance = None

from core.config import get_settings  # noqa: E402
from core.logging.setup import setup_logging  # noqa: E402

setup_logging("pytest", get_settings().logging)

from apps.worker_manifest.runtime import wire_brokers  # noqa: E402
from core.tasks.registry import queue_broker  # noqa: E402

wire_brokers()

from apps.flows.src.models import FlowConfig, NodeConfig  # noqa: E402
from apps.flows.src.tasks.flow_tasks import process_flow_task  # noqa: E402
from core.clients.llm import MockLLM, get_global_mock_llm, setup_mock_responses  # noqa: E402
from core.models.context_models import Context  # noqa: E402
from core.models.identity_models import Company, User  # noqa: E402
from core.tracing.provider import shutdown_tracing  # noqa: E402
from tests.fixtures.ai_provider_defaults import make_test_company  # noqa: E402

_flows_worker_broker = queue_broker("flows_worker")
if _flows_worker_broker is None or id(process_flow_task.broker) != id(_flows_worker_broker):
    raise RuntimeError(
        "process_flow_task привязан к другому broker, чем очередь flows_worker: "
        "TaskIQ worker не сможет выполнять enqueue из HTTP."
    )


@pytest_asyncio.fixture(scope="session", autouse=True)
async def close_test_http_sessions():
    """Finish pending HTTP transports before pytest closes the shared event loop."""
    from tests.fixtures.aiohttp_cleanup import close_all_open_aiohttp_sessions

    yield
    await close_all_open_aiohttp_sessions()


def pytest_sessionfinish(session, exitstatus):
    import logging

    if not hasattr(session.config, "workerinput") and not session.config.option.collectonly:
        from tests.ui.perf.report import rebuild_summary

        rebuild_summary()
    shutdown_tracing()
    logging.shutdown()


_OFFLINE_PACKAGES = (
    "tests/browser/test_control_pointer_click.py::", "tests/clients/", "tests/core/ai/",
    "tests/core/sandbox/guest/", "tests/provider_litserve/", "tests/rag/unit/",
    "tests/search/unit/", "tests/utils/",
)


@pytest.fixture(scope="session", autouse=True)
def platform_resources(request: pytest.FixtureRequest) -> None:
    """A mixed session opens one set of shared resources per worker, before app lifespans."""
    if any(not item.nodeid.startswith(_OFFLINE_PACKAGES) for item in request.session.items):
        request.getfixturevalue("setup_database_before_tests")


@pytest_asyncio.fixture(scope="session")
async def setup_database_before_tests(shared_setup: "SharedSetup", openfga_settings) -> AsyncIterator[None]:
    """Verify and seed shared infrastructure once. Every worker owns its local pools."""
    from core.config import get_settings
    from core.db.migration_manifest import bootstrap_migration_registry
    from core.db.oxyde_runtime import oxyde_databases
    from tests.fixtures.openfga import managed_authz
    from tests.fixtures.platform_setup import prepare_platform

    async def prepare_standalone() -> None:
        async with managed_authz(openfga_settings) as authz:
            await prepare_platform(authz)

    bootstrap_migration_registry()
    shared_url = str(get_settings().database.shared_url)
    async with oxyde_databases(default_url=shared_url, shared_url=shared_url):
        await shared_setup.once("platform", prepare_standalone)
        yield


def pytest_addoption(parser):
    parser.addoption(
        "--crawl-live-llm", action="store_true",
        help="Проверить обогащение Crawl через реальный пул Linnex LLM.",
    )
    parser.addoption(
        "--worktracker-http-load", action="store_true",
        help="Запустить полный профиль личного списка с 100 000 задач на тестовом стенде.",
    )
    parser.addoption(
        "--wait-for-stack",
        action="store_true",
        help="Дождаться освобождения общего тестового стенда перед запуском.",
    )


def pytest_configure(config: pytest.Config) -> None:
    """Guard одного pytest-контроллера и подготовка каталога junitxml."""
    import pathlib

    # --collect-only (IDE discovery) не запускает тесты и не трогает БД —
    # контроллер не захватываем, иначе фоновый discovery конфликтует с make test.
    if not hasattr(config, "workerinput") and not config.option.collectonly:
        from contextlib import ExitStack

        from scripts.testing.resources import RESOURCE_DIR, run_resources
        from scripts.testing.sandbox_kata import local_guest_budget
        from scripts.testing.stack_lock import acquire_stack
        from tests.scheduling import GUEST_BUDGET

        config.stash[GUEST_BUDGET] = local_guest_budget()

        try:
            config.add_cleanup(acquire_stack(wait=bool(config.getoption("--wait-for-stack"))).close)
        except RuntimeError as exc:
            raise pytest.UsageError(str(exc)) from exc

        # Make shares the owner across pytest, native devices and load tests.
        # A standalone pytest controller owns the same resources for all its workers.
        if RESOURCE_DIR not in os.environ:
            lifetime = ExitStack()
            config.add_cleanup(lifetime.close)
            os.environ[RESOURCE_DIR] = str(lifetime.enter_context(run_resources()).directory)
            lifetime.callback(os.environ.pop, RESOURCE_DIR, None)

        # Пока контроллер ждал стенд, test-up мог заменить store и модель.
        # Дочерние процессы и приложения должны получить одинаковые настройки.
        from tests.fixtures.test_database_env import load_openfga_test_env_overlay

        overlay = load_openfga_test_env_overlay()
        TEST_DATABASE_ENV.update(overlay)
        os.environ.update(overlay)

    # create_service_app фиксирует настройки DI при импорте. Замена глобального
    # settings после этого не меняет уже созданное приложение Flows.
    import apps.flows.main  # noqa: F401

    junitxml_path = config.getoption("--junitxml", default=None)
    if junitxml_path:
        junit_path = pathlib.Path(junitxml_path)
        junit_path.parent.mkdir(parents=True, exist_ok=True)


def _is_sandbox_runtime_test(nodeid: str) -> bool:
    return nodeid.startswith((
        "tests/capabilities/",
        "tests/flows/integration/",
        "tests/flows/e2e/",
        "tests/flows/api/test_code_api.py",
        "tests/flows/api/test_node_execute.py",
        "tests/flows/core/agent/test_tool_node.py",
        "tests/flows/core/tasks/test_tasks.py",
    ))


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Only exceptions to pytest.ini. Explicit deadlines win except for NETWORKLE setup."""
    for item in items:
        nodeid = item.nodeid
        marker = item.get_closest_marker("timeout")
        if item.get_closest_marker("real_taskiq"):
            if marker is None:
                item.add_marker(pytest.mark.timeout(180, func_only=False))
        elif nodeid.startswith("tests/networkle/e2e/"):
            value = marker.args[0] if marker and marker.args else None
            seconds = max(120, value) if isinstance(value, (int, float)) else 120
            item.own_markers = [mark for mark in item.own_markers if mark.name != "timeout"]
            item.add_marker(pytest.mark.timeout(seconds, func_only=False))
        elif marker is not None:
            continue
        elif nodeid.startswith((
            "tests/core/rag/test_execute_reembed_tick_integration.py",
            "tests/core/websocket/test_notification_e2e.py",
        )) or (nodeid.startswith("tests/rag/test_pgvector_provider.py") and "delete_orphan_company_chunks" in nodeid):
            item.add_marker(pytest.mark.timeout(120, func_only=False))
        elif _is_sandbox_runtime_test(nodeid):
            item.add_marker(pytest.mark.timeout(180, func_only=True))
        elif nodeid.startswith((
            "tests/core/integrations/test_google_workspace_emulator_auth.py",
            "tests/frontend/test_team_act_as.py",
        )):
            item.add_marker(pytest.mark.timeout(30, func_only=True))
        elif nodeid.startswith("tests/core/api/test_demo_auth.py"):
            item.add_marker(pytest.mark.timeout(60, func_only=False))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_call(item) -> Generator[None, object, object]:
    """
    Для real_taskiq: снимаем старый alarm в начале call и ставим новый
    с тем же faulthandler_timeout только на фазу call (тело теста).
    """
    if not item.get_closest_marker("real_taskiq") and not _is_sandbox_runtime_test(item.nodeid):
        return (yield)
    import faulthandler

    from _pytest.faulthandler import (
        fault_handler_stderr_fd_key,
        get_exit_on_timeout_config_value,
        get_timeout_config_value,
    )

    faulthandler.cancel_dump_traceback_later()
    timeout = get_timeout_config_value(item.config)
    if timeout > 0:
        stderr = item.config.stash[fault_handler_stderr_fd_key]
        exit_on = get_exit_on_timeout_config_value(item.config)
        faulthandler.dump_traceback_later(timeout, file=stderr, exit=exit_on)
    try:
        return (yield)
    finally:
        faulthandler.cancel_dump_traceback_later()


_FIRST_FAIL_DUMP = RUN_DIR / "pytest-first-fail.txt"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, Any, None]:
    """xdist -x печатает traceback только после drain. Первый fail — сразу на диск."""
    _ = item
    outcome = yield
    report = outcome.get_result()
    if report.when != "call" or not report.failed or _FIRST_FAIL_DUMP.exists():
        return
    _FIRST_FAIL_DUMP.write_text(f"{report.nodeid}\n{report.longrepr}\n", encoding="utf-8")


def _skip_autouse_test_context(request: pytest.FixtureRequest) -> bool:
    """ASGI-клиенты с Bearer auth: контекст выставляет AuthMiddleware, не test_user.

    In-process DI и HTTP в одном тесте: test_context нужен после
    ASGI (middleware restore внешнего Context). Не скипать.
    """
    direct_di_fixtures = (
        "networkle_di",
        "di",
        "worktracker_di",
        "wiki_di",
    )
    if any(name in request.fixturenames for name in direct_di_fixtures):
        return False
    asgi_client_fixtures = (
        "frontend_client",
        "flows_client",
        "flows_client_http",
        "networkle_client",
        "worktracker_client",
        "worktracker_client_http",
        "wiki_client_http",
        "rag_client_http",
        "office_client",
        "office_client_http",
        "sync_client",
        "sync_client_http",
        "rag_client",
        "voice_client",
        "wiki_client",
        "wiki_client_member",
        "wiki_client_company2",
    )
    if any(name in request.fixturenames for name in asgi_client_fixtures):
        if "api" in request.node.nodeid:
            return True
        if any(
            name.startswith("auth_headers") or name.startswith("auth_token")
            for name in request.fixturenames
        ):
            return True
    return False


@pytest_asyncio.fixture(autouse=True)
async def test_context(request: pytest.FixtureRequest):
    """
    Тестовый Context с company AI override (make_test_company).

    Async autouse: contextvars должны жить в том же asyncio task, что и тест
    (flow.run / llm_node читают get_context). Sync-фикстура теряет Context
    при создании task для async-фикстур вроде google_api_emulator.

    Не применяется к API/ASGI тестам с Bearer auth (контекст — AuthMiddleware).
    """
    if _skip_autouse_test_context(request):
        yield None
        return
    from core.context import clear_context, set_context
    from core.models.context_models import Context
    from core.models.identity_models import User

    test_ctx = Context(
        user=User(user_id="test_user", name="Test User"),
        active_company=make_test_company(company_id="system", name="System"),
        session_id="test_session",
        channel="test",
        metadata={"user_id": "test_user", "email": "test@example.com", "grps": []},
    )
    set_context(test_ctx)
    yield test_ctx
    clear_context()


@pytest.fixture
def unique_id() -> str:
    """
    Уникальный ID для изоляции тестовых данных.
    Используется для создания уникальных имен сущностей в БД.
    """
    return uuid.uuid4().hex[:12]


@pytest.fixture(autouse=True)
def platform_test_scope() -> Generator[str, None, None]:
    """
    Уникальный test scope на каждый тест — адресная маршрутизация MockLLM.

    Sync-фикстура: биндит ``test_scope`` в лог-контекст главного потока
    xdist-воркера, поэтому каждая asyncio-задача теста (LLM-вызовы, kiq)
    наследует scope через copy-on-create contextvars. Дальше scope едет по
    платформенным рельсам: X-Test-Scope в HTTP/WS, label ``test_scope`` в
    TaskIQ (см. core/test_scope.py).
    """
    from core.logging import bind_log_context, unbind_log_context
    from core.test_scope import LOG_TEST_SCOPE

    scope = f"test_{uuid.uuid4().hex[:12]}"
    bind_log_context(**{LOG_TEST_SCOPE: scope})
    yield scope
    unbind_log_context(LOG_TEST_SCOPE)


@pytest.fixture(autouse=True)
def enforce_no_test_doubles(request: pytest.FixtureRequest) -> None:
    """Fail closed when a no_test_doubles test requests a known double fixture."""
    strict = request.node.get_closest_marker("no_test_doubles")
    if strict is None:
        return
    forbidden = {
        "monkeypatch",
        "mock_context",
        "mock_llm",
        "mock_llm_capture",
        "mock_llm_redis",
        "mock_llm_with_queue",
        "mocker",
    }
    if strict.kwargs.get("allow_mock_llm") is True:
        forbidden.difference_update({"mock_llm_capture", "mock_llm_redis"})
    requested = sorted(forbidden.intersection(request.fixturenames))
    if requested:
        pytest.fail(f"no_test_doubles test requested forbidden fixtures: {requested}")


@pytest.fixture(autouse=True)
def _inject_test_scope_header(
    request: pytest.FixtureRequest,
    platform_test_scope: str,
) -> None:
    """
    Все httpx2-клиенты тестового процесса несут заголовок ``X-Test-Scope``.

    Патчится ``build_request`` — единая точка сборки запроса для ASGI и
    реального HTTP транспорта. Сервисы читают заголовок в AccessLogMiddleware
    и прокидывают дальше (ServiceClient, A2A, TaskIQ labels).
    """
    if request.node.get_closest_marker("no_test_doubles"):
        return

    import httpx2

    from core.test_scope import TEST_SCOPE_HEADER

    monkeypatch = request.getfixturevalue("monkeypatch")
    if not isinstance(monkeypatch, pytest.MonkeyPatch):
        raise TypeError("monkeypatch fixture must be pytest.MonkeyPatch")

    original_async_build_request = httpx2.AsyncClient.build_request
    original_sync_build_request = httpx2.Client.build_request

    def async_build_request_with_scope(self, *args: Any, **kwargs: Any) -> httpx2.Request:
        http_request = original_async_build_request(self, *args, **kwargs)
        if TEST_SCOPE_HEADER not in http_request.headers:
            http_request.headers[TEST_SCOPE_HEADER] = platform_test_scope
        return http_request

    def sync_build_request_with_scope(self, *args: Any, **kwargs: Any) -> httpx2.Request:
        http_request = original_sync_build_request(self, *args, **kwargs)
        if TEST_SCOPE_HEADER not in http_request.headers:
            http_request.headers[TEST_SCOPE_HEADER] = platform_test_scope
        return http_request

    monkeypatch.setattr(httpx2.AsyncClient, "build_request", async_build_request_with_scope)
    monkeypatch.setattr(httpx2.Client, "build_request", sync_build_request_with_scope)


@pytest.fixture
def mock_context() -> Context:
    """
    Фикстура для мок Context в тестах.
    Используется когда тесты вызывают process_flow_task напрямую, минуя middleware.
    """
    return Context(
        user=User(user_id="test_user", name="Test User"),
        active_company=make_test_company(company_id="system", name="System"),
        session_id="test_session",
        channel="test",
        metadata={"user_id": "test_user", "email": "test@example.com", "grps": []},
    )


@pytest.fixture
def mock_llm() -> MockLLM:
    """
    Фикстура MockLLM.

    Единственный мок в тестах - имитация ответов LLM.
    Все остальное (state, flow, nodes, tools) - реальные объекты.
    """
    return setup_mock_responses(default_response="Test response")


@pytest.fixture
def mock_llm_with_queue():
    """
    Фабрика для создания MockLLM с очередью ответов.
    Для локального выполнения (sync_tools).

    Пример:
        def test_flow(mock_llm_with_queue, sync_tools):
            mock = mock_llm_with_queue([
                "First response",
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "2+2"}},
                "Final answer"
            ])
    """

    def _factory(responses: List[Any]) -> MockLLM:
        return setup_mock_responses(response_queue=responses)

    return _factory


@pytest_asyncio.fixture
async def mock_llm_capture(di, platform_test_scope):
    """
    Журнал LLM-вызовов MockLLM за текущий тест; возвращает callable-читатель.

    `MockLLM` в любом процессе (granian, TaskIQ workers, локальные вызовы)
    пишет каждый вызов с активным test scope в `mock_llm:capture:<scope>`.
    Запись содержит `model`, `messages` (role + plain text + parts),
    `tools`, `response_format`. Никаких моков продакшна и monkeypatch.

    Пример:
        async def test_smth(mock_llm_capture, mock_llm_redis):
            await mock_llm_redis([{"type": "text", "content": "..."}])
            ...  # запускаем сценарий
            calls = await mock_llm_capture()  # все вызовы LLM в порядке прихода
    """
    from core.clients.llm.mock import (
        read_mock_llm_capture,
        start_mock_llm_capture,
        stop_mock_llm_capture,
    )

    _ = await start_mock_llm_capture(di.redis_client, platform_test_scope)

    async def _read():
        return await read_mock_llm_capture(di.redis_client, platform_test_scope)

    try:
        yield _read
    finally:
        await stop_mock_llm_capture(di.redis_client, platform_test_scope)


@pytest_asyncio.fixture
async def mock_llm_redis(di, platform_test_scope):
    """Очередь mock-ответов LLM, адресованная test scope текущего теста.

    MockLLM в любом процессе снимает ответы строго из
    `mock_llm:responses:<scope>` по scope из своего request-контекста —
    параллельные тесты не пересекаются.

    Пример:
        async def test_integration(mock_llm_redis):
            await mock_llm_redis([
                {"type": "text", "content": "Response"}
            ])
    """
    from core.clients.llm.mock import clear_mock_responses_redis, setup_mock_responses_redis

    async def _factory(responses: List[Any]) -> None:
        await setup_mock_responses_redis(
            di.redis_client, responses, test_scope=platform_test_scope
        )

    yield _factory
    await clear_mock_responses_redis(di.redis_client, test_scope=platform_test_scope)


@pytest.fixture
def state():
    from tests.flows.fixtures.state import workflow_state

    return workflow_state(task_id="test-task-id", context_id="test-context-id", user_id="test-user")


@pytest.fixture(autouse=True)
def reset_mock_llm(request: pytest.FixtureRequest):
    """
    Автоматический сброс MockLLM перед каждым тестом.
    Обеспечивает изоляцию тестов.
    """
    yield
    if request.node.get_closest_marker("no_test_doubles"):
        return
    mock = get_global_mock_llm("mock-gpt-4")
    if mock:
        mock.reset()


@pytest.fixture(autouse=True)
def sync_tools(request: pytest.FixtureRequest, service_processes):
    """
    Выполняет tools и agent tasks синхронно без TaskIQ worker.

    autouse=True - применяется ко всем тестам автоматически.
    Это обеспечивает единообразное поведение во всех тестах.

    Для тестов реального TaskIQ worker используйте маркер:
        @pytest.mark.real_taskiq

    Патчит:
    - ``core.tasks.enqueue`` (и локальные импорты ``enqueue`` в producer-модулях) —
      выполняет задачи синхронно по ``TaskSpec``; задаче с ``di: Di`` передаётся DI
      её процесса из ``service_processes``, как это делает ``task_di`` воркера.

    Redis Pub/Sub не подменяется: стриминг идёт через реальный Redis из контейнера.
    """
    if request.node.get_closest_marker("no_test_doubles") or request.node.get_closest_marker(
        "real_taskiq"
    ):
        yield
        return
    monkeypatch = request.getfixturevalue("monkeypatch")
    if not isinstance(monkeypatch, pytest.MonkeyPatch):
        raise TypeError("monkeypatch fixture must be pytest.MonkeyPatch")
    import apps.flows.realtime.company_operations as flows_company_module
    import apps.flows.src.channels.a2a as flows_a2a_channel_module
    import apps.flows.src.channels.base as flows_base_channel_module
    import apps.flows.src.tasks.dispatch as flows_dispatch_module
    import apps.idle.tasks.push_notification_tasks as push_notification_tasks
    import apps.networkle.services.entity_service as networkle_entity_service_module
    import apps.networkle.services.task_service as networkle_task_service_module
    import apps.networkle.tasks.analysis_tasks as networkle_analysis_tasks
    import apps.networkle.tasks.daily_summary_tasks as networkle_daily_summary_tasks
    import apps.networkle.tasks.draft_repair_tasks as networkle_draft_repair_tasks
    import apps.networkle.tasks.knowledge_import_tasks as networkle_knowledge_import_tasks
    import apps.networkle.tasks.namespace_integration_tasks as networkle_namespace_integration_tasks
    import apps.networkle.tasks.note_markdown_tasks as networkle_note_markdown_tasks
    import apps.rag.realtime.operations as rag_operations_module
    import apps.rag.tasks.indexing_tasks as rag_indexing_tasks
    import apps.sync.realtime.handlers as sync_handlers_module
    import apps.sync.realtime.notification_tasks as sync_notification_tasks
    import apps.sync.realtime.tasks as sync_realtime_tasks
    import apps.sync.services.message_service as sync_message_service_module
    import apps.sync.services.recording_service as sync_recording_service_module
    import core.mail.enqueue as mail_enqueue_module
    import core.tasks.kicker as task_kicker_module
    from apps.flows.src.tasks import (
        company_init_tasks,
        flow_tasks,
        llm_tasks,
        scheduled_tasks,
        tool_tasks,
    )
    from apps.flows.src.tasks.task_names import (
        TASK_EXECUTE_SCHEDULED,
        TASK_EXECUTE_TOOL,
        TASK_INIT_COMPANY_RESOURCES,
        TASK_INVOKE_LLM,
        TASK_PROCESS_FLOW,
    )
    from apps.idle.tasks.task_names import (
        TASK_PUSH_NOTIFICATION_SEND,
        TASK_SEND_TASK_UPDATE,
    )
    from apps.networkle.tasks.task_names import (
        NETWORKLE_FORMAT_NOTE_DESCRIPTION_MARKDOWN,
        NETWORKLE_PROCESS_NOTE,
        NETWORKLE_REBUILD_DAILY_SUMMARY,
        NETWORKLE_REBUILD_PERIOD_SUMMARY,
        NETWORKLE_REPAIR_NOTE_ANALYSIS_DRAFT,
        NETWORKLE_RUN_KNOWLEDGE_IMPORT,
        NETWORKLE_RUN_NAMESPACE_INTEGRATION_JOB,
    )
    from apps.rag.tasks.task_names import RAG_INDEX_FILE
    from apps.sync.realtime.task_names import (
        DELIVER_CHANNEL_MESSAGE_NOTIFICATION,
        DELIVER_SYNC_MENTION_NOTIFICATION,
        SYNC_AGGREGATE_CALL_TRANSCRIPT,
        SYNC_FINALIZE_RECORDING,
        SYNC_SPEECH_TO_CHAT_POLL,
        SYNC_TRANSCRIBE_AUDIO_MESSAGE,
        SYNC_TRANSCRIBE_VIDEO_MESSAGE,
    )
    from core.mail.task_names import (
        MAIL_ARCHIVE,
        MAIL_DELETE,
        MAIL_IDLE_SUPERVISOR,
        MAIL_MARK_SEEN,
        MAIL_MARK_UNSEEN,
        MAIL_MOVE,
        MAIL_RAG_INDEX,
        MAIL_SEND,
        MAIL_STAR,
        MAIL_SYNC_BINDING,
        MAIL_SYNC_TICK,
        MAIL_TRASH,
    )
    from core.tasks.registry import TaskSpec, get_task_spec
    from tests.fixtures.service_processes import task_di_class

    class SyncTaskResult:
        """Имитация результата TaskIQ task."""

        def __init__(self, result=None, error=None):
            self._result = result
            self.is_err = error is not None
            self.return_value = result
            self.error = error
            self.task_id = f"sync-task-{uuid.uuid4().hex}"

        async def wait_result(self):
            return self

    async def sync_tool_kiq(tool_id, args, state, *, di):
        """Выполняет tool синхронно."""
        from core.context import get_context

        ctx = get_context()
        context_data = ctx.to_dict() if ctx is not None else None
        try:
            result = await tool_tasks.execute_tool(
                tool_id, args, state, context_data=context_data, di=di
            )
            return SyncTaskResult(result)
        except Exception as exc:
            return SyncTaskResult(error=exc)

    import contextvars as _contextvars

    _process_flow_nesting: _contextvars.ContextVar[int] = _contextvars.ContextVar(
        "sync_tools_process_flow_nesting", default=0
    )
    _process_flow_deferred: _contextvars.ContextVar[list[dict[str, object]] | None] = _contextvars.ContextVar(
        "sync_tools_process_flow_deferred", default=None
    )

    async def sync_agent_kiq(**kwargs):
        """Выполняет agent task синхронно.

        Внешний вызов каскада владеет deferred-очередью вложенных process_flow:
        дренирует её FIFO после возврата process_flow_task — session lock уже
        освобождён телом задачи, как в проде, где nested enqueue подбирает другой
        worker. Inline-исполнение вложенных внутри родителя воспроизводило circular
        wait (handoff ре-ентерит lock предка), fire-and-forget create_task —
        недетерминированный порядок потребления mock LLM. Drain даёт обе гарантии:
        детерминированный FIFO-каскад внутри запроса и отсутствие взаимных блокировок.
        """
        from core.context import get_context, set_context

        saved_context = get_context()
        owns_queue = _process_flow_deferred.get() is None
        queue_token = None
        if owns_queue:
            queue_token = _process_flow_deferred.set([])
        nesting_token = _process_flow_nesting.set(_process_flow_nesting.get() + 1)
        try:
            result = await flow_tasks.process_flow_task(**kwargs)
            outcome = SyncTaskResult(result)
        except Exception as exc:
            outcome = SyncTaskResult(error=exc)
        finally:
            _process_flow_nesting.reset(nesting_token)
            if saved_context:
                set_context(saved_context)
        if owns_queue:
            deferred = _process_flow_deferred.get()
            try:
                while deferred:
                    nested_kwargs = deferred.pop(0)
                    await sync_agent_kiq(**nested_kwargs)
            finally:
                if queue_token is not None:
                    _process_flow_deferred.reset(queue_token)
        return outcome

    async def _sync_call(task_func, *args, **kwargs):
        try:
            return SyncTaskResult(await task_func(*args, **kwargs))
        except Exception as exc:
            return SyncTaskResult(error=exc)

    networkle_background_task_names = frozenset(
        {
            NETWORKLE_REBUILD_DAILY_SUMMARY,
            NETWORKLE_REBUILD_PERIOD_SUMMARY,
        }
    )

    def _log_background_task_failure(task: asyncio.Task[object]) -> None:
        from core.logging import get_logger

        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            get_logger(__name__).error(
                "sync_tools.background_task_failed",
                task_name=task.get_name(),
                exc_info=exc,
            )

    async def sync_send_task_update_kiq(task_id, context_id, state, message=None, is_final=False):
        """Выполняет send_task_update синхронно."""
        result = await push_notification_tasks.send_task_update(
            task_id, context_id, state, message, is_final
        )
        return SyncTaskResult(result)

    async def sync_send_webhook_kiq(url, payload, token=None, credentials=None):
        """Выполняет send_webhook синхронно. Ошибки игнорируются как в реальном TaskIQ с ретраями."""
        try:
            result = await push_notification_tasks.send_webhook(url, payload, token, credentials)
            return SyncTaskResult(result)
        except Exception:
            return SyncTaskResult({"success": False})

    async def _mail_task_ack(*args, **kwargs):
        _ = (args, kwargs)
        return None

    task_name_handlers = {
        TASK_PROCESS_FLOW: sync_agent_kiq,
        TASK_EXECUTE_TOOL: sync_tool_kiq,
        TASK_EXECUTE_SCHEDULED: scheduled_tasks.execute_scheduled_task,
        TASK_INVOKE_LLM: llm_tasks.invoke_llm,
        TASK_INIT_COMPANY_RESOURCES: company_init_tasks.init_company_resources,
        TASK_SEND_TASK_UPDATE: sync_send_task_update_kiq,
        TASK_PUSH_NOTIFICATION_SEND: sync_send_webhook_kiq,
        NETWORKLE_PROCESS_NOTE: networkle_analysis_tasks.process_note_task,
        NETWORKLE_REPAIR_NOTE_ANALYSIS_DRAFT: networkle_draft_repair_tasks.repair_note_analysis_draft_task,
        NETWORKLE_FORMAT_NOTE_DESCRIPTION_MARKDOWN: networkle_note_markdown_tasks.format_note_description_markdown_task,
        NETWORKLE_RUN_KNOWLEDGE_IMPORT: networkle_knowledge_import_tasks.run_knowledge_import_task,
        NETWORKLE_RUN_NAMESPACE_INTEGRATION_JOB: networkle_namespace_integration_tasks.run_namespace_integration_job,
        NETWORKLE_REBUILD_DAILY_SUMMARY: networkle_daily_summary_tasks.rebuild_daily_summary_task,
        NETWORKLE_REBUILD_PERIOD_SUMMARY: networkle_daily_summary_tasks.rebuild_period_summary_task,
        SYNC_TRANSCRIBE_AUDIO_MESSAGE: sync_realtime_tasks.sync_transcribe_audio_message_task,
        SYNC_TRANSCRIBE_VIDEO_MESSAGE: sync_realtime_tasks.sync_transcribe_video_message_task,
        SYNC_AGGREGATE_CALL_TRANSCRIPT: sync_realtime_tasks.sync_aggregate_call_transcript_task,
        SYNC_FINALIZE_RECORDING: sync_realtime_tasks.sync_finalize_recording_task,
        SYNC_SPEECH_TO_CHAT_POLL: sync_realtime_tasks.sync_speech_to_chat_poll_task,
        DELIVER_CHANNEL_MESSAGE_NOTIFICATION: (
            sync_notification_tasks.deliver_channel_message_notification
        ),
        DELIVER_SYNC_MENTION_NOTIFICATION: (
            sync_notification_tasks.deliver_sync_mention_notification
        ),
        RAG_INDEX_FILE: rag_indexing_tasks.index_rag_file_task,
        # Mail worker tasks требуют IdleDi и IMAP port теста.
        # Offline-тесты бьют MailService напрямую; worker path — в
        # test_mail_complete_client_taskiq.
        # Здесь только ack, чтобы enqueue не падал на «неизвестный task».
        MAIL_SYNC_TICK: _mail_task_ack,
        MAIL_SYNC_BINDING: _mail_task_ack,
        MAIL_MARK_SEEN: _mail_task_ack,
        MAIL_MARK_UNSEEN: _mail_task_ack,
        MAIL_SEND: _mail_task_ack,
        MAIL_MOVE: _mail_task_ack,
        MAIL_TRASH: _mail_task_ack,
        MAIL_ARCHIVE: _mail_task_ack,
        MAIL_DELETE: _mail_task_ack,
        MAIL_STAR: _mail_task_ack,
        MAIL_RAG_INDEX: _mail_task_ack,
        MAIL_IDLE_SUPERVISOR: _mail_task_ack,
    }
    task_functions_behind_wrappers = {
        sync_agent_kiq: flow_tasks.process_flow_task,
        sync_tool_kiq: tool_tasks.execute_tool,
        sync_send_task_update_kiq: push_notification_tasks.send_task_update,
        sync_send_webhook_kiq: push_notification_tasks.send_webhook,
    }

    async def sync_enqueue(
        task,
        *args,
        priority=None,
        override_request_id=None,
        override_trace_id=None,
        service_name=None,
        background_kind=None,
        extra_labels=None,
        **kwargs,
    ):
        _ = (
            priority,
            override_request_id,
            override_trace_id,
            service_name,
            background_kind,
            extra_labels,
        )
        spec = get_task_spec(task) if not isinstance(task, TaskSpec) else task
        handler = task_name_handlers.get(spec)
        if handler is None:
            # Lookup by name for string-keyed callers
            handler = next(
                (h for s, h in task_name_handlers.items() if s.name == spec.name),
                None,
            )
        if handler is None:
            raise AssertionError(f"Неизвестный TaskIQ task: {spec.name!r}")
        di_class = task_di_class(task_functions_behind_wrappers.get(handler, handler))  # pyright: ignore
        if di_class is not None:
            kwargs["di"] = await service_processes.di(di_class)
        if handler is sync_agent_kiq:
            if _process_flow_nesting.get() > 0:
                # Вложенный enqueue из исполняющегося flow: откладывается в FIFO-очередь
                # внешнего вызова и исполняется после завершения текущей задачи —
                # продакшн-семантика fire-and-forget в брокер с детерминированным
                # порядком подбора (см. sync_agent_kiq).
                deferred = _process_flow_deferred.get()
                if deferred is not None:
                    deferred.append(dict(kwargs))
                    return SyncTaskResult(result=None)
            return await sync_agent_kiq(**kwargs)
        if handler is sync_tool_kiq:
            return await sync_tool_kiq(*args, **kwargs)
        if handler is sync_send_task_update_kiq:
            return await sync_send_task_update_kiq(*args, **kwargs)
        if handler is sync_send_webhook_kiq:
            return await sync_send_webhook_kiq(*args, **kwargs)
        if spec in networkle_background_task_names:
            async def run_background() -> object:
                return await handler(*args, **kwargs)

            bg_task = asyncio.create_task(run_background(), name=spec.name)
            bg_task.add_done_callback(_log_background_task_failure)
            return SyncTaskResult(result=None)
        return await _sync_call(handler, *args, **kwargs)

    for module in (
        task_kicker_module,
        mail_enqueue_module,
        flows_base_channel_module,
        flows_dispatch_module,
        flows_a2a_channel_module,
        flows_company_module,
        networkle_task_service_module,
        networkle_entity_service_module,
        sync_message_service_module,
        sync_recording_service_module,
        sync_handlers_module,
        sync_realtime_tasks,
        rag_operations_module,
    ):
        monkeypatch.setattr(module, "enqueue", sync_enqueue)
    yield None


@pytest_asyncio.fixture(scope="session")
async def app(taskiq_worker, networkle_worker, service_processes):
    """
    Реальное FastAPI приложение flows с lifespan (``service_processes``): FlowsDi собран.
    Зависит от taskiq_worker/networkle_worker — воркеры стека должны быть готовы.

    scope="session" - приложение поднимается один раз на все тесты.
    При pytest-xdist каждый gw-worker поднимает свой lifespan независимо.

    ВАЖНО: Scheduler НЕ запускается автоматически! Тесты которым нужен scheduler
    должны явно использовать фикстуру taskiq_scheduler.
    """
    _ = taskiq_worker, networkle_worker
    return await service_processes.app("flows")


@pytest_asyncio.fixture(scope="session")
async def client(app, auth_token_system):
    """
    Async HTTP клиент для agents API тестов.
    Поднимает реальный сервис через ASGI.
    Использует авторизацию с компанией "system" т.к. агенты загружаются в system.

    scope="session" - клиент создается один раз на все тесты.
    """
    transport = ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {auth_token_system}"}
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as ac:
        yield ac


@pytest.fixture(scope="session")
def di(app):
    """FlowsDi процесса flows. Зависит от app, чтобы lifespan уже отработал."""
    from apps.flows.di import FlowsDi
    from core.di import require_di

    return require_di(app, FlowsDi)


@pytest_asyncio.fixture
async def worktracker_di(service_processes):
    """WorktrackerDi приложения worktracker с lifespan (``service_processes``)."""
    from apps.worktracker.di import WorktrackerDi
    from core.di import require_di

    return require_di(await service_processes.app("worktracker"), WorktrackerDi)


@pytest_asyncio.fixture(scope="session")
async def networkle_di(openfga_settings, service_processes):
    """NetworkleDi приложения networkle с lifespan (``service_processes``)."""
    from apps.networkle.di import NetworkleDi
    from core.di import require_di

    _ = openfga_settings
    return require_di(await service_processes.app("networkle"), NetworkleDi)


@pytest_asyncio.fixture(scope="session")
async def rag_worker_di(service_processes):
    """RagDi процесса rag_worker (``service_processes``)."""
    from apps.rag.di import RagDi

    return await service_processes.di(RagDi)


@pytest_asyncio.fixture(scope="session")
async def idle_worker_di(service_processes):
    """IdleDi процесса idle_worker (``service_processes``)."""
    from apps.idle.di import IdleDi

    return await service_processes.di(IdleDi)


@pytest.fixture(scope="session")
def frontend_di(frontend_app):
    """FrontendDi того же процесса, что frontend_app."""
    from apps.frontend.di import FrontendDi
    from core.di import require_di

    return require_di(frontend_app, FrontendDi)


@pytest.fixture(scope="session")
def inline_tools():
    """
    Inline tool конфиги для тестов.

    Возвращает dict с готовыми конфигами встроенных tools.
    Используй вместо строковых ссылок типа "calculator".
    """
    return {
        "calculator": {
            "tool_id": "calculator",
            "description": "Вычисляет математические выражения",
            "parameters_schema": {
                "type": "object",
                "properties": {
                    "expression": {"type": "string", "description": "Математическое выражение"}
                },
                "required": ["expression"],
            },
            "code": "async def execute(args: dict, state: dict = None):\n    import ast\n    import operator\n    expr = args.get('expression', '0')\n    if not isinstance(expr, str):\n        expr = str(expr)\n    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}\n    def _eval(node):\n        if isinstance(node, ast.Expression): return _eval(node.body)\n        if isinstance(node, ast.Constant): return node.value\n        if isinstance(node, ast.BinOp): return ops[type(node.op)](_eval(node.left), _eval(node.right))\n        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub): return -_eval(node.operand)\n        raise ValueError(f\"Unsupported: {type(node)}\")\n    return f\"Результат: {_eval(ast.parse(expr, mode='eval'))}\"\n",
        },
        "finish": {
            "tool_id": "finish",
            "description": "Завершает агента и возвращает финальный ответ",
            "parameters_schema": {
                "type": "object",
                "properties": {"answer": {"type": "string", "description": "Финальный ответ"}},
                "required": ["answer"],
            },
            "code": "async def execute(args: dict, state: dict = None):\n    return args.get('answer', '')",
            "react_role": "exit",
        },
        "ask_user": {
            "tool_id": "ask_user",
            "description": "Задает вопрос пользователю",
            "parameters_schema": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "Вопрос для пользователя"}
                },
                "required": ["question"],
            },
            "code": 'async def execute(args: dict, state: dict = None):\n    q = args.get("question")\n    if not q or not str(q).strip():\n        raise ValueError("ask_user: question обязателен")\n    raise FlowInterrupt(question=str(q).strip())\n',
        },
        "reason": {
            "tool_id": "reason",
            "description": "Рассуждение агента",
            "parameters_schema": {
                "type": "object",
                "properties": {"thought": {"type": "string", "description": "Ход мысли"}},
                "required": ["thought"],
            },
            "code": "async def execute(args: dict, state: dict = None):\n    return args.get('thought', '')",
            "react_role": "reason",
        },
    }


@pytest_asyncio.fixture
async def flows_app(app):
    """
    Тот же экземпляр agents-приложения, что и ``app`` (единый lifespan в фикстуре ``app``).

    Раньше ``flows_app`` отдавал приложение без lifespan: HTTP через ``flows_client`` мог
    выполняться до ``di``/``app``, а TaskIQ и Redis для flows оставались в частично
    инициализированном состоянии относительно сессии тестов.
    """
    yield app


@pytest_asyncio.fixture(scope="session")
async def frontend_app(service_processes: "ServiceProcesses") -> FastAPI:
    """FastAPI приложение frontend с lifespan (``service_processes``), одно на сессию."""
    return await service_processes.app("frontend")


@pytest_asyncio.fixture
async def flows_client(flows_app):
    """
    HTTP клиент для тестирования agents API.

    Пример:
        async def test_api(flows_client):
            response = await flows_client.get("/flows/api/health")
            assert response.status_code == 200
    """
    async with AsyncClient(
        transport=ASGITransport(app=flows_app), base_url="http://testserver",
        headers={"Host": "linnex.io"},
    ) as client:
        yield client


@pytest_asyncio.fixture
async def frontend_client(frontend_app: FastAPI) -> AsyncIterator[AsyncClient]:
    """
    HTTP клиент для тестирования frontend API.

    Пример:
        async def test_api(frontend_client):
            response = await frontend_client.get("/api/health")
            assert response.status_code == 200
    """
    async with AsyncClient(
        transport=ASGITransport(app=frontend_app),
        base_url="http://linnex.io",
        follow_redirects=True,
    ) as client:
        yield client


@pytest_asyncio.fixture
async def frontend_client_with_auth(frontend_app, auth_token):
    """
    HTTP клиент с предустановленным auth token в cookies.

    Пример:
        async def test_api(frontend_client_with_auth):
            response = await frontend_client_with_auth.get("/api/something")
            assert response.status_code == 200
    """
    async with AsyncClient(
        transport=ASGITransport(app=frontend_app),
        base_url="http://testserver",
        cookies={"auth_token": auth_token},
        follow_redirects=True,
        headers={"Host": "linnex.io"},
    ) as client:
        yield client


@pytest_asyncio.fixture
async def test_agent(app, di):
    """
    Создает тестового агента для API тестов.

    Пример:
        async def test_api(frontend_client, test_agent):
            # test_agent.flow_id == "test_agent"
    """
    from apps.flows.src.models.flow_config import FlowConfig

    agent = FlowConfig(
        flow_id="test_agent",
        name="Test Agent",
        entry="main",
        nodes={"main": {"node_type": "llm_node", "prompt": "Test prompt"}},
    )
    await FlowConfig.create_version(agent)
    yield agent
    await FlowConfig.delete_by_flow_id("test_agent")


@pytest_asyncio.fixture
async def test_agent_fixture(app, unique_id, di):
    """
    Создает уникального тестового агента с автоматической очисткой.

    Гарантирует удаление агента даже если тест упал.

    Пример:
        async def test_something(test_agent_fixture):
            flow_id, di = test_agent_fixture
            # Создайте агента с flow_id
            # Очистка произойдёт автоматически
    """

    flow_ids_to_cleanup = []

    def register_agent(flow_id: str):
        """Регистрирует flow_id для последующей очистки."""
        flow_ids_to_cleanup.append(flow_id)
        return flow_id

    yield (register_agent, di)
    for flow_id in flow_ids_to_cleanup:
        try:
            await FlowConfig.delete_by_flow_id(flow_id)
        except Exception:
            pass


@pytest_asyncio.fixture
async def auth_token(frontend_di):
    """
    Создает авторизованного пользователя с компанией и возвращает токен.

    Пример:
        async def test_auth(frontend_client, auth_token):
            response = await frontend_client.get(
                "/api/companies/me",
                headers={"Authorization": f"Bearer {auth_token}"}
            )
    """
    import uuid

    from core.authz.company_sync import sync_company_member_roles
    from core.models.identity_models import User
    from core.utils.tokens import get_token_service

    user_id = f"test_user_{uuid.uuid4().hex[:8]}"
    company_id = f"test_company_{uuid.uuid4().hex[:8]}"
    company_subdomain = f"test-{uuid.uuid4().hex[:8]}"
    company = Company(
        company_id=company_id,
        name="Test Company",
        subdomain=company_subdomain,
        owner_user_id=user_id,
        members={user_id: ["owner", "admin"]},
    )
    await Company.set(company)

    # Сохраняем пользователя ДО обновления system_company.members,
    # чтобы middleware CompanyResolver видел user.companies с "system" при любом порядке выполнения.
    user = User(
        user_id=user_id,
        name="Test User",
        emails=[f"{user_id}@test.com"],
        companies={company_id: ["owner", "admin"], "system": ["admin"]},
        active_company_id=company_id,
    )
    await User.set(user)

    system_company = await Company.get("system")
    if system_company is None:
        system_company = Company(
            company_id="system",
            name="System",
            subdomain="system",
            owner_user_id=user_id,
            members={user_id: ["admin"]},
        )
        await Company.set(system_company)
    else:
        # Атомарный merge членства: read-modify-write всей строки `system`
        # теряет параллельные добавления и сериализует xdist-воркеров.
        await Company.put_member_roles("system", user_id, ["admin"])

    await sync_company_member_roles(
        frontend_di.authz_service,
        company_id=company_id,
        user_id=user_id,
        roles=["owner", "admin"],
    )
    await sync_company_member_roles(
        frontend_di.authz_service,
        company_id="system",
        user_id=user_id,
        roles=["admin"],
    )

    token_service = get_token_service()
    token = token_service.create_token(user_id, company_id=company_id)
    return token


@pytest_asyncio.fixture
async def auth_headers(auth_token):
    """
    Фикстура для авторизационных заголовков.
    Middleware поддерживает как cookies, так и Authorization header.

    Пример:
        async def test_api(frontend_client, auth_headers):
            response = await frontend_client.get(
                "/api/something",
                headers=auth_headers
            )
    """
    return {"Authorization": f"Bearer {auth_token}"}


@pytest_asyncio.fixture
async def rag_provider_pgvector(rag_app: FastAPI):
    """
    Реальный pgvector провайдер для тестов.

    Использует PostgreSQL с расширением pgvector для хранения embeddings.
    """
    from apps.rag.di import RagDi
    from core.config import get_settings
    from core.config.models import RAGProviderConfig
    from core.config.openai_v1_base_url import openai_v1_base_url
    from core.di import require_di
    from core.files.reader import FileReader
    from core.rag.embedding_runtime import resolve_rag_embedding_runtime
    from core.rag.providers.pgvector_provider import PgVectorProvider

    settings = get_settings()
    config = RAGProviderConfig(db_url=os.environ["DATABASE__RAG_URL"])
    embedding_runtime = resolve_rag_embedding_runtime(
        settings.rag.embedding,
        settings.llm,
        openai_v1_base_url(settings.server.get_service_url("provider_litserve")),
    )
    provider = PgVectorProvider(config, embedding_runtime,
        billing_service=make_test_billing_service())
    FileReader.configure_asset_persist(require_di(rag_app, RagDi).files_service)
    return provider


@pytest.fixture
def unique_namespace_name(unique_id):
    """
    Уникальное имя namespace для изоляции тестов.

    Пример:
        def test_namespace(rag_client, unique_namespace_name):
            response = await rag_client.post(
                "/rag/api/v1/namespaces",
                json={"name": unique_namespace_name}
            )
    """
    return f"test_namespace_{unique_id}"


@pytest.fixture(scope="session")
def test_a2a_sample():
    """
    URL тестового A2A sample из docker-compose-test.yaml.
    Контейнер слушает 8005, на хосте проброшен порт 18052.
    """
    return os.environ.get("TEST_A2A_SAMPLE_URL", "http://localhost:18052")


@pytest_asyncio.fixture
async def test_node_in_db(di, unique_id):
    """Создает тестовую ноду в БД для валидации."""
    from apps.flows.src.models.enums import NodeType

    node_id = f"test_node_{unique_id}"
    node = NodeConfig(
        node_id=node_id, name="Test Node", node_type=NodeType.LLM_NODE, prompt="Test prompt"
    )
    await NodeConfig.set(node)
    yield node_id
    await NodeConfig.delete_by_id(node_id)


@pytest_asyncio.fixture
async def test_agent_for_tool(di, unique_id):
    """Создает тестового агента для использования как tool."""
    from apps.flows.src.models import FlowConfig

    flow_id = f"test_agent_{unique_id}"
    agent = FlowConfig(
        flow_id=flow_id,
        name="Test Agent as Tool",
        entry="main",
        nodes={"main": {"node_type": "code", "code": "async def run(args, state):\n    return state"}},
    )
    await FlowConfig.create_version(agent)
    yield flow_id
    await FlowConfig.delete_by_flow_id(flow_id)
