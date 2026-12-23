"""
HTTP клиенты для тестирования сервисов платформы.

Каждый клиент:
- Использует AsyncClient для async HTTP запросов
- Поддерживает как ASGI transport (для быстрых unit тестов), так и реальный HTTP (для E2E тестов)
- Автоматически настраивает base_url для соответствующего сервиса
- Поддерживает аутентификацию через headers

Использование:

    # Unit тесты (ASGI transport)
    async def test_api(flows_client):
        response = await flows_client.get("/flows/api/v1/flows")
        assert response.status_code == 200

    # E2E тесты (реальный HTTP)
    async def test_e2e(flows_client_http):
        response = await flows_client_http.get("/flows/api/v1/flows")
        assert response.status_code == 200
"""

import hashlib
from collections.abc import AsyncIterator, Iterator
from functools import partial
from typing import Any, override

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import (
    URL,
    ASGITransport,
    AsyncBaseTransport,
    AsyncClient,
    AsyncHTTPTransport,
    Request,
    Response,
)

from apps.networkle.di import NetworkleDi
from core.di import require_di
from tests.fixtures.auth import Accounts, CompanySessions
from tests.fixtures.networkle_test_setup import (
    networkle_workspace,
    provision_networkle_test_namespace,
)
from tests.fixtures.service_processes import ServiceProcesses
from tests.fixtures.services import LiveStack
from tests.fixtures.shared_setup import SharedFixture, SharedSetup
from tests.voice.builders import VoiceSockets

# ASGI-клиенты с Host: linnex.io получают 307 на apex домен; base_url должен
# совпадать с Host, иначе httpx2 сбрасывает Authorization при cross-host redirect.
_PLATFORM_ASGI_BASE_URL = "http://linnex.io"
# Real HTTP e2e: очередь granian под -n10. httpx2 default 5s → ReadTimeout на enable/enqueue.
# Длинный граф всё равно SendMessage returnImmediately + GetTask poll (a2a.mdc § Клиенты).
_E2E_HTTP_TIMEOUT_SECONDS = 60.0

# rag_worker импортируется из tests.conftest через pytest
# Он объявлен там как session-scoped фикстура


@pytest.fixture(autouse=True)
def patch_service_clients_asgi(
    request: pytest.FixtureRequest,
    service_processes: ServiceProcesses,
) -> None:
    """
    Универсальный патч для ServiceClient, направляющий запросы между сервисами
    через ASGITransport в приложение того же процесса с запущенным lifespan.
    """
    if request.node.get_closest_marker("no_test_doubles") or request.node.get_closest_marker(
        "no_service_client_patch"
    ):
        return

    monkeypatch = request.getfixturevalue("monkeypatch")
    if not isinstance(monkeypatch, pytest.MonkeyPatch):
        raise TypeError("monkeypatch fixture must be pytest.MonkeyPatch")

    from core.clients.service_client import ServiceClient
    from core.config import get_settings, set_settings
    from core.config.base import BaseSettings
    from core.internal_context_headers import (
        HEADER_COMPANY_ID,
        HEADER_INITIATOR_USER_ID,
        HEADER_SESSION_ID,
        HEADER_SIGNATURE,
        HEADER_USER_ID,
        build_internal_context_headers,
    )

    async def get_service_app(service: str) -> FastAPI | None:
        if service == "voice":
            return request.getfixturevalue("voice_app")
        return await service_processes.hosted_app(service)

    original_request = ServiceClient.request

    async def mocked_request(self: ServiceClient, service: str, method: str, path: str, **kwargs: Any) -> Any:
        app = await get_service_app(service)
        if not app:
            # Если приложение не найдено (или это внешний сервис), используем оригинальный HTTP-запрос
            return await original_request(self, service, method, path, **kwargs)

        # Собираем заголовки из контекста (как в оригинальном ServiceClient)
        include_content_type = "files" not in kwargs
        headers = self._build_headers(include_content_type=include_content_type)
        if "headers" in kwargs:
            headers.update(kwargs.pop("headers"))

        timeout = kwargs.pop("timeout", 30.0)
        req_kwargs = {k: v for k, v in kwargs.items() if k != "headers"}

        # Роутеры create_service_app: /{url_route_segment}/api/v1.
        # Публичный сегмент иногда ≠ ключ ServiceClient (office→documents, …).
        # ServiceClient часто зовёт /api/v1/... — дописываем префикс; полный /documents/... не трогаем.
        _asgi_path_prefix: dict[str, str] = {
            "office": "documents",
            "inference": "inference",
        }
        service_prefix = _asgi_path_prefix.get(service, service)
        request_path = path
        if not path.startswith(f"/{service_prefix}/") and not path.startswith(f"/{service}/"):
            request_path = f"/{service_prefix}{path}"

        preserved: BaseSettings = get_settings()
        service_settings = getattr(app.state, "settings", None)
        if isinstance(service_settings, BaseSettings):
            set_settings(service_settings)
            # Headers were signed under caller settings; target app verifies with
            # its own settings.jwt_secret_key. Re-sign after the switch.
            context_company_id = headers.get(HEADER_COMPANY_ID)
            context_user_id = headers.get(HEADER_USER_ID)
            if (
                HEADER_SIGNATURE in headers
                and isinstance(context_company_id, str)
                and context_company_id.strip()
                and isinstance(context_user_id, str)
                and context_user_id.strip()
            ):
                headers.update(
                    build_internal_context_headers(
                        company_id=context_company_id,
                        user_id=context_user_id,
                        initiator_user_id=headers.get(HEADER_INITIATOR_USER_ID),
                        session_id=headers.get(HEADER_SESSION_ID),
                    )
                )
        try:
            async with asgi_client(app, timeout=timeout) as client:
                response = await client.request(method, request_path, headers=headers, **req_kwargs)
            # Мы не используем response.raise_for_status() здесь, так как оригинальный request
            # обрабатывает ошибки самостоятельно (ServiceClientError)
            if response.is_error:
                from core.clients.service_client import ServiceClientError

                raise ServiceClientError(
                    f"HTTP {response.status_code} при запросе к {service} (ASGI): {response.text}",
                    status_code=response.status_code,
                    response_text=response.text,
                )

            if response.content:
                return response.json()
            return None
        finally:
            set_settings(preserved)

    monkeypatch.setattr(ServiceClient, "request", mocked_request)


# ==============================================================================
# ASGI-клиенты (для unit-тестов)
# ==============================================================================

def asgi_client(
    app: FastAPI, headers: dict[str, str] | None = None, *,
    timeout: float = 5.0, follow_redirects: bool = False, peer_id: str | None = None, origin: str = _PLATFORM_ASGI_BASE_URL,
) -> AsyncClient:
    """Separate cookie jars. A named peer has the same address at the socket and the proxy."""
    defaults = {"Host": URL(origin).netloc.decode("ascii")}
    if peer_id is None:
        transport = ASGITransport(app=app)
    else:
        if not peer_id.strip():
            raise ValueError("Expected a non-empty peer ID")
        digest = hashlib.sha256(peer_id.encode()).digest()
        ip = f"10.{digest[0]}.{digest[1]}.{digest[2]}"
        defaults["X-Forwarded-For"] = ip
        transport = ASGITransport(app=app, client=(ip, 12345))
    return AsyncClient(
        transport=transport,
        base_url=origin,
        timeout=timeout,
        headers={**defaults, **(headers or {})},
        follow_redirects=follow_redirects,
    )


@pytest_asyncio.fixture
async def networkle_app(service_processes: ServiceProcesses) -> FastAPI:
    return await service_processes.app("networkle")


@pytest_asyncio.fixture
async def rag_app(service_processes: ServiceProcesses):
    """FastAPI приложение RAG с lifespan (``service_processes``)."""
    return await service_processes.app("rag")


@pytest_asyncio.fixture
async def rag_client(rag_app, rag_worker):
    """
    HTTP клиент для RAG API (ASGI transport).

    Использует ASGI transport для быстрых unit тестов без запуска реального сервера.

    Зависимости:
    - rag_app: FastAPI приложение
    - rag_worker: для обработки документов
    """
    async with asgi_client(rag_app) as client:
        yield client


@pytest_asyncio.fixture(scope="session")
async def search_app(service_processes: ServiceProcesses):
    """FastAPI приложение search с lifespan (``service_processes``)."""
    return await service_processes.app("search")


@pytest_asyncio.fixture
async def search_client(search_app, setup_database_before_tests, auth_headers_system):
    """HTTP клиент для Search API (ASGI transport)."""
    _ = setup_database_before_tests
    async with asgi_client(search_app, auth_headers_system) as client:
        yield client


@pytest_asyncio.fixture(scope="session")
async def networkle_companies_initialized(
    auth_token_system: str, auth_token_company2: str, backend_accounts: Accounts,
    networkle_di: NetworkleDi, shared_setup: SharedSetup,
) -> CompanySessions:
    """Token fixtures establish membership before a single producer prepares both backend tenants."""
    sessions = backend_accounts.sessions(auth_token_system, auth_token_company2)

    async def prepare() -> None:
        await sessions.prepare_companies(partial(networkle_workspace, di=networkle_di))

    await shared_setup.once(SharedFixture.networkle_companies_initialized, prepare)
    return sessions


@pytest_asyncio.fixture
async def networkle_client(
    networkle_companies_initialized: CompanySessions,
    rag_app,
    rag_service,
    flows_service,
    rag_worker,
    unique_id,
    auth_headers_system,
    auth_headers_company2,
    networkle_app: FastAPI,
):
    """
    HTTP клиент для NETWORKLE API (ASGI transport, lifespan из ``service_processes``).

    Пространство ``g_{unique_id}`` собирается в процессе: шаблон sales одной
    вставкой типов, без отдельного HTTP на каждый тип.
    """
    _ = auth_headers_system, auth_headers_company2
    await provision_networkle_test_namespace(
        require_di(networkle_app, NetworkleDi).namespace_template_service,
        networkle_companies_initialized, unique_id,
    )
    async with asgi_client(networkle_app, follow_redirects=True) as client:
        yield client


@pytest_asyncio.fixture
async def sync_app(service_processes: ServiceProcesses):
    """FastAPI приложение Sync с lifespan (``service_processes``)."""
    return await service_processes.app("sync")


@pytest_asyncio.fixture(scope="session")
async def office_app(service_processes: ServiceProcesses, setup_database_before_tests: None):
    """Office owns FileReader configuration for the process, including asset persistence."""
    _ = setup_database_before_tests
    return await service_processes.app("office")


@pytest_asyncio.fixture
async def office_client(office_app):
    """HTTP-клиент для BFF office (ASGI). Миграции platform_office — в setup_database_before_tests."""
    async with asgi_client(office_app) as client:
        yield client


@pytest.fixture
def voice_app(monkeypatch: pytest.MonkeyPatch):
    """
    FastAPI приложение voice с mock-провайдерами STT/TTS/VAD.

    Используется как sync fixture — доступна и для sync (TestClient / WS),
    и для async (voice_client) тестов.

    Устанавливает provider = 'mock' для всех провайдеров через monkeypatch env,
    сбрасывает синглтон ``core.config.get_settings``, кэш ``voice_resolver``,
    затем локальные синглтоны ``VoiceServiceSettings`` и voice.
    Voice использует рабочие адаптеры с тестовыми клиентами из core.clients.

    Имена переменных окружения следуют вложенности `BaseSettings` с
    `env_nested_delimiter="__"`: например `VOICE__STT__PROVIDER`,
    `VOICE__TTS__PROVIDER`, `VOICE__VAD__PROVIDER` задают deployment-default
    в `settings.voice.{stt,tts,vad}.provider`.
    """
    monkeypatch.setenv("VOICE__STT__PROVIDER", "mock")
    monkeypatch.setenv("VOICE__TTS__PROVIDER", "mock")
    monkeypatch.setenv("VOICE__VAD__PROVIDER", "mock")

    import core.config.base as config_base
    from apps.voice.config import reset_voice_settings
    from core.ai.runtime import reset_voice_runtime_for_tests

    monkeypatch.setattr(config_base, "_settings_instance", None)
    reset_voice_runtime_for_tests()
    reset_voice_settings()

    from core.context import clear_context

    clear_context()

    from apps.voice.main import app

    yield app

    clear_context()
    reset_voice_runtime_for_tests()
    reset_voice_settings()


@pytest.fixture
def voice_sockets(voice_app: FastAPI, auth_token_system: str) -> Iterator[VoiceSockets]:
    with TestClient(voice_app, cookies={"auth_token": auth_token_system}) as client:
        yield VoiceSockets(client)


@pytest_asyncio.fixture
async def voice_client(voice_app):
    """HTTP-клиент для voice API (ASGI) внутри lifespan приложения этого теста."""
    async with (
        voice_app.router.lifespan_context(voice_app),
        asgi_client(voice_app) as client,
    ):
        yield client


@pytest_asyncio.fixture
async def worktracker_client(worktracker_app, auth_headers_system):
    """HTTP клиент для Worktracker API (ASGI transport)."""
    async with asgi_client(worktracker_app, auth_headers_system) as client:
        yield client


@pytest_asyncio.fixture
async def worktracker_app(service_processes: ServiceProcesses):
    """FastAPI приложение worktracker с lifespan (``service_processes``)."""
    return await service_processes.app("worktracker")


@pytest_asyncio.fixture
async def secrets_app(service_processes: ServiceProcesses):
    """FastAPI приложение secrets с lifespan (``service_processes``)."""
    return await service_processes.app("secrets")


@pytest_asyncio.fixture
async def secrets_client(secrets_app, setup_database_before_tests, auth_headers_system):
    """HTTP клиент для Secrets API (ASGI transport)."""
    _ = setup_database_before_tests
    async with asgi_client(secrets_app, auth_headers_system) as client:
        yield client


@pytest_asyncio.fixture
async def secrets_client_user2(secrets_app, setup_database_before_tests, auth_headers_system_user2):
    """HTTP клиент Secrets API от имени второго члена system-компании (ASGI transport)."""
    _ = setup_database_before_tests
    async with asgi_client(secrets_app, auth_headers_system_user2) as client:
        yield client


@pytest_asyncio.fixture
async def sync_client(sync_app, sync_worker):
    """
    HTTP клиент для Sync API (ASGI, lifespan включён).

    Зависит от sync_worker: эндпоинты с enqueue(SYNC_*) ждут очередь sync.
    """
    async with asgi_client(sync_app) as client:
        yield client


# ==============================================================================
# HTTP-клиенты (для E2E-тестов с реальными серверами)
# ==============================================================================

class ServiceClients(AsyncBaseTransport):
    """One connection pool per worker. Each client owns its cookies, auth and headers."""

    def __init__(self, pool: AsyncHTTPTransport, stack: LiveStack) -> None:
        self._pool = pool
        self._stack = stack

    @override
    async def handle_async_request(self, request: Request) -> Response:
        return await self._pool.handle_async_request(request)

    def open(
        self, service: str, headers: dict[str, str] | None = None, *, timeout: float = _E2E_HTTP_TIMEOUT_SECONDS,
    ) -> AsyncClient:
        return AsyncClient(
            base_url=self._stack.http(service),
            timeout=timeout,
            headers=headers,
            transport=self,
            trust_env=False,
        )


@pytest_asyncio.fixture(scope="session")
async def service_clients(live_stack: LiveStack) -> AsyncIterator[ServiceClients]:
    async with AsyncHTTPTransport(trust_env=False) as pool:
        yield ServiceClients(pool, live_stack)


@pytest_asyncio.fixture
async def flows_client_http(flows_service: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = flows_service
    async with service_clients.open("flows") as client:
        yield client


@pytest_asyncio.fixture
async def office_client_http(office_service: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = office_service
    async with service_clients.open("office") as client:
        yield client


@pytest_asyncio.fixture
async def sync_client_http(sync_service: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = sync_service
    async with service_clients.open("sync") as client:
        yield client


@pytest_asyncio.fixture
async def frontend_client_http(frontend_service: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = frontend_service
    async with service_clients.open("frontend") as client:
        yield client


@pytest_asyncio.fixture
async def secrets_client_http(secrets_service: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = secrets_service
    async with service_clients.open("secrets") as client:
        yield client


@pytest_asyncio.fixture
async def scheduler_client_http(
    scheduler_service: None,
    service_clients: ServiceClients,
) -> AsyncIterator[AsyncClient]:
    _ = scheduler_service
    async with service_clients.open("scheduler") as client:
        yield client


@pytest_asyncio.fixture
async def search_client_http(search_service: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = search_service
    async with service_clients.open("search") as client:
        yield client


@pytest_asyncio.fixture
async def wiki_client_http(wiki_service_http: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = wiki_service_http
    async with service_clients.open("wiki") as client:
        yield client


@pytest_asyncio.fixture
async def rag_client_http(rag_service: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = rag_service
    async with service_clients.open("rag") as client:
        yield client


@pytest_asyncio.fixture
async def worktracker_client_http(
    worktracker_http_service: None,
    service_clients: ServiceClients,
) -> AsyncIterator[AsyncClient]:
    _ = worktracker_http_service
    async with service_clients.open("worktracker") as client:
        yield client


@pytest_asyncio.fixture
async def networkle_client_http(
    networkle_service: None,
    service_clients: ServiceClients,
) -> AsyncIterator[AsyncClient]:
    _ = networkle_service
    async with service_clients.open("networkle") as client:
        yield client


@pytest_asyncio.fixture
async def shop_client_http(shop_service: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = shop_service
    async with service_clients.open("shop") as client:
        yield client


@pytest_asyncio.fixture
async def stock_client_http(stock_service: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = stock_service
    async with service_clients.open("stock") as client:
        yield client


@pytest_asyncio.fixture
async def realtime_client_http(realtime_service: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = realtime_service
    async with service_clients.open("realtime") as client:
        yield client


@pytest_asyncio.fixture
async def realtime_session_client(
    realtime_service: None,
    auth_headers_system: dict[str, str],
    service_clients: ServiceClients,
) -> AsyncIterator[AsyncClient]:
    _ = realtime_service
    async with service_clients.open("realtime", auth_headers_system) as client:
        yield client


@pytest_asyncio.fixture
async def realtime_session_client_user2(
    realtime_service: None,
    auth_headers_system_user2: dict[str, str],
    service_clients: ServiceClients,
) -> AsyncIterator[AsyncClient]:
    _ = realtime_service
    async with service_clients.open("realtime", auth_headers_system_user2) as client:
        yield client


@pytest_asyncio.fixture
async def centrifugo_http(centrifugo_service: None, service_clients: ServiceClients) -> AsyncIterator[AsyncClient]:
    _ = centrifugo_service
    async with service_clients.open("centrifugo", timeout=10.0) as client:
        yield client
