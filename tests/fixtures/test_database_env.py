"""
URL PostgreSQL для pytest и дочерних процессов (Granian, TaskIQ).

Должны совпадать с `migrations/postgres/init.sql` и `os.environ` в conftest.py:
отдельная БД на каждый каталог `migrations/<db>/`, иначе `oxyde_migrations` одной базы смешивается с другой.

Сервисы тест-окружения используют нестандартные порты чтобы не конфликтовать с dev:
  postgres  → 54322 (dev: 54321)
  redis     → 63792 (dev: 63791)
  redis-realtime → 63793 (dev: 8098)
  seaweedfs → 19002 (dev: 19001)
  livekit   → 7890  (dev: 7880)
  centrifugo → 19000 (dev: 8000)
  openfga   → 9093  (dev: 9090)
"""

import os
from collections.abc import MutableMapping
from pathlib import Path

from core.secrets.signing import derive_execution_token_keypair_from_secret


def _service_ports(**defaults: int) -> dict[str, int]:
    ports: dict[str, int] = {}
    owners: dict[int, str] = {}
    for name, default in defaults.items():
        key = f"TEST_{name}_PORT"
        port = int(os.environ.get(key, default))
        if not 1 <= port <= 65535:
            raise ValueError(f"{key} must be between 1 and 65535")
        if port in owners:
            raise ValueError(f"{owners[port]} and {key} must differ (both {port})")
        owners[port] = key
        ports[name] = port
    return ports


TEST_ROUTER_CONTROL_TOKEN = "test-only-router-control-service-token"
TEST_ROUTER_INFERENCE_TOKEN = "test-only-router-inference-replica-token"
TEST_WARMUP_PRIVATE, TEST_WARMUP_PUBLIC = derive_execution_token_keypair_from_secret("test-only-replica-warmup")
TEST_IDENTITY_PRIVATE, TEST_IDENTITY_PUBLIC = derive_execution_token_keypair_from_secret("test-only-router-identity")
TEST_PERMIT_PRIVATE, TEST_PERMIT_PUBLIC = derive_execution_token_keypair_from_secret("test-only-router-permits")
_PORTS = _service_ports(FLOWS=9001, RAG=9002, NETWORKLE=9003, SANDBOX=9029, ROUTER_PROVIDER=19031)
TEST_FLOWS_PORT = _PORTS["FLOWS"]
TEST_RAG_PORT = _PORTS["RAG"]
TEST_NETWORKLE_PORT = _PORTS["NETWORKLE"]
TEST_SANDBOX_PORT = _PORTS["SANDBOX"]
TEST_ROUTER_PROVIDER_PORT = _PORTS["ROUTER_PROVIDER"]


# Match the IPv4-only port published by docker-compose-test.yaml for every service.
TEST_POSTGRES_PORT = 54322
_POSTGRES_TEST = f"postgresql+asyncpg://platform_user:admin@127.0.0.1:{TEST_POSTGRES_PORT}"
_ROOT = Path(__file__).resolve().parents[2]
_OPENFGA_TEST_ENV_PATH = _ROOT / "reports" / "openfga-test.env"

# HS256 в PyJWT требует >=32 байт для platform auth / execution tokens.
TEST_HS256_JWT_SECRET = "platform-test-hs256-jwt-secret-32b!"
TEST_ROUTER_SIGNING_ENV = {
    "ROUTER_WARMUP_PUBLIC_KEY": TEST_WARMUP_PUBLIC,
    "ROUTER_PERMIT_PRIVATE_KEY": TEST_PERMIT_PRIVATE,
    "ROUTER_PERMIT_PUBLIC_KEY": TEST_PERMIT_PUBLIC,
    "ROUTER_INTENT_PUBLIC_KEY": derive_execution_token_keypair_from_secret(TEST_HS256_JWT_SECRET)[1],
}
# LiveKit server (current image) rejects API secrets shorter than 32 characters.
TEST_LIVEKIT_API_SECRET = "platform-test-livekit-secret-32b!"
TEST_OFFICE_JWT_SECRET = "test-onlyoffice-jwt-secret"
if len(TEST_HS256_JWT_SECRET) < 32:
    raise ValueError("TEST_HS256_JWT_SECRET must be at least 32 bytes for HS256 tests")
if len(TEST_LIVEKIT_API_SECRET) < 32:
    raise ValueError("TEST_LIVEKIT_API_SECRET must be at least 32 characters for LiveKit")

_BYPASS = ("localhost", "127.0.0.1", "::1", ".localhost", "lvh.me", ".lvh.me", ".invalid")

# Controller, xdist workers, applications and service probes share the same endpoints.
_TEST_SERVICE_ENV: dict[str, str] = {
    "ROUTER_IDENTITY_PUBLIC_KEY": TEST_IDENTITY_PUBLIC,
    # Локальные сервисы тест-стека не должны идти через внешний HTTP_PROXY.
    # `.invalid` — зарезервированный TLD фейковых доменов тестов: через прокси
    # он даёт 502/ProxyError вместо детерминированного ConnectError.
    "NO_PROXY": ",".join(_BYPASS),
    "no_proxy": ",".join(_BYPASS),
    # Платформенный egress-прокси из conf.local.json разработчика не должен
    # делать тесты недетерминированными: несуществующий домен через живой
    # прокси даёт 502/ProxyError вместо ConnectError. Тесты стратегий прокси
    # патчат _platform_proxy_active явно и от этого флага не зависят.
    "PROXY__ENABLED": "false",
    # HF-метаданные не нужны ни в одном тесте: иначе ленивый hf_hub_download
    # (transformers и т.п.) уходит в http_backoff через мёртвый прокси
    # и воркер виснет до SIGKILL. Offline → кэш или мгновенный fallback.
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "SERVER__DEFAULT_TENANT_ID": "test_tenant",
    "SERVER__FLOWS_SERVICE_URL": f"http://localhost:{TEST_FLOWS_PORT}",
    "SERVER__RAG_SERVICE_URL": f"http://localhost:{TEST_RAG_PORT}",
    "SERVER__NETWORKLE_SERVICE_URL": f"http://localhost:{TEST_NETWORKLE_PORT}",
    "SERVER__FRONTEND_SERVICE_URL": "http://localhost:9004",
    "SERVER__SYNC_SERVICE_URL": "http://localhost:9005",
    "SERVER__BROWSER_SERVICE_URL": "http://localhost:9009",
    "BROWSER__CRAWL_PROBE_URL": "https://example.com/",
    "BROWSER__WARM_IDLE_SEC": "0",
    "BROWSER__CDP_URL": "http://127.0.0.1:19222",
    "SERVER__OFFICE_SERVICE_URL": "http://localhost:9008",
    "SERVER__VOICE_SERVICE_URL": "http://localhost:9015",
    "SERVER__SANDBOX_SERVICE_URL": f"http://127.0.0.1:{TEST_SANDBOX_PORT}",
    "SERVER__WORKTRACKER_SERVICE_URL": "http://localhost:9021",
    "SERVER__SECRETS_SERVICE_URL": "http://localhost:9022",
    "SERVER__SCHEDULER_SERVICE_URL": "http://localhost:9006",
    "SERVER__SEARCH_SERVICE_URL": "http://localhost:9010",
    "SERVER__WIKI_SERVICE_URL": "http://localhost:9023",
    "SERVER__REALTIME_SERVICE_URL": "http://localhost:9025",
    "SERVER__STOCK_SERVICE_URL": "http://localhost:9026",
    "SERVER__SHOP_SERVICE_URL": "http://localhost:9027",
    "SERVER__GEO_SERVICE_URL": "http://127.0.0.1:9028",
    "SERVER__ROUTER_SERVICE_URL": "http://127.0.0.1:9030",
    "SERVER__ENV": "test",
    # Export test spans only to the test Alloy, never to the developer's OTLP receiver.
    "TRACING__OTLP_ENDPOINT": "http://127.0.0.1:4327",
    "TRACING__TEMPO_ENABLED": "false",
    "OFFICE__DOCUMENT_SERVER_PUBLIC_URL": "http://localhost:18088",
    "OFFICE__CALLBACK_PUBLIC_BASE_URL": "http://host.docker.internal:9008",
    "REALTIME__CENTRIFUGO_API_URL": "http://127.0.0.1:19000/api",
    "REALTIME__CENTRIFUGO_API_KEY": "platform-test-centrifugo-http-api-key",
    "CENTRIFUGO_WS_URL": "ws://127.0.0.1:19000/connection/websocket",
    "DATABASE__SEARCH_URL": f"{_POSTGRES_TEST}/platform_search",
    "SECRETS__ENCRYPTION_KEY": "test-secrets-encryption-key-fixed",
    "S3__ENABLED": "true",
    "S3__ENDPOINT_URL": "http://localhost:19002",
    "S3__BUCKET_NAME": "test-bucket",
    "S3__ACCESS_KEY_ID": "s3admin",
    "S3__SECRET_ACCESS_KEY": "s3admin",
    "S3__REGION_NAME": "us-east-1",
    "S3__PROVIDER": "seaweedfs",
    "S3__PATH_STYLE": "true",
    "LLM__PROVIDER": "openrouter",
    "LLM__OPENROUTER__API_KEY": "sk-test-key",
    "RAG__ENABLED": "true",
    "RAG__DEFAULT_PROVIDER": "pgvector",
    "RAG__PROVIDERS__PGVECTOR__ENABLED": "true",
    # См. tests/conftest.py: тестовый pgvector использует deterministic embeddings;
    # inference остаётся каноничным embedding provider без внешнего API key.
    "RAG__EMBEDDING__PROVIDER": "inference",
    "RAG__EMBEDDING__API__MODEL": "qwen/qwen3-embedding-0.6b",
    "RAG__EMBEDDING__API__DIMENSION": "1024",
    "RAG__EMBEDDING__API__MRL_OUTPUT_DIMENSION": "1024",
    "RAG__DOCUMENT_INDEXING__SEARCH_DEFAULTS__RERANKER__ENABLED": "true",
    "VOICE__STT__PROVIDER": "mock",
    "VOICE__STT__MOCK_TRANSCRIPT_TEXT": "Тестовая транскрипция sync worker",
}


def ensure_local_no_proxy() -> None:
    """Добавляет localhost/127.0.0.1/::1 в NO_PROXY текущего процесса.

    urllib (readiness-пробы) и httpx2 (клиенты фикстур) честно ходят через
    HTTP(S)_PROXY шелла: без bypass локальные адреса уезжают на внешний прокси,
    который не видит localhost пользователя. Внешний egress при этом продолжает
    идти через прокси — NO_PROXY только расширяет список обхода. `lvh.me`
    резолвится в 127.0.0.1 и тоже должен обходить прокси. `.invalid` —
    TLD несуществующих доменов тестов: прокси отвечает на него 502/ProxyError,
    а тестам нужен детерминированный ConnectError напрямую.
    """
    for key in ("NO_PROXY", "no_proxy"):
        bypass = [part.strip() for part in os.environ.get(key, "").split(",") if part.strip()]
        for host in _BYPASS:
            if host not in bypass:
                bypass.append(host)
        os.environ[key] = ",".join(bypass)


def load_openfga_test_env_overlay() -> dict[str, str]:
    """reports/openfga-test.env после `make test-up` (store/model ids). Без файла — OpenFGA off."""
    if not _OPENFGA_TEST_ENV_PATH.is_file():
        return {}
    overlay: dict[str, str] = {}
    for line in _OPENFGA_TEST_ENV_PATH.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#") or "=" not in raw:
            continue
        key, value = raw.split("=", 1)
        if key.startswith(("OPENFGA__", "TRACING__")):
            overlay[key] = value
    return overlay


TEST_IDENTITY_ROLE = "test_router_identity"
TEST_IDENTITY_PASSWORD = "test-only-identity-db-local"


def router_identity_env() -> dict[str, str]:
    overlay = load_openfga_test_env_overlay()
    return {
        "ROUTER_IDENTITY_DSN": (
            f"postgresql://{TEST_IDENTITY_ROLE}:{TEST_IDENTITY_PASSWORD}@127.0.0.1:{TEST_POSTGRES_PORT}/platform_shared?sslmode=disable"
        ),
        "ROUTER_IDENTITY_PRIVATE_KEY": TEST_IDENTITY_PRIVATE,
        **{name: overlay[name] for name in (
            "OPENFGA__API_URL", "OPENFGA__STORE_ID", "OPENFGA__AUTHORIZATION_MODEL_ID", "OPENFGA__API_TOKEN",
        ) if name in overlay},
    }


TEST_DATABASE_ENV: dict[str, str] = {
    # Apex-форма как в проде (linnex.io): короткие ссылки и invite-join — company-neutral
    # ground, иначе subdomain-host резолвит чужую компанию и 403 ломает кросс-компанейский
    # вход ещё до рендера карточки (company_resolver membership enforcement).
    "SERVER__PLATFORM_PUBLIC_BASE_URL": "http://lvh.me:9004",
    "DATABASE__POOL_MAX_CONNECTIONS": "2",
    # Параллельный старт ~30 процессов стека штормит PG accept: дефолтные 30s
    # на слабой машине не хватает медленнейшему сервису (inference импортирует torch).
    "DATABASE__POOL_ACQUIRE_TIMEOUT_SECONDS": "90",
    "DATABASE__SHARED_URL": f"{_POSTGRES_TEST}/platform_shared",
    "DATABASE__FLOWS_URL": f"{_POSTGRES_TEST}/platform_agents",
    "DATABASE__NETWORKLE_URL": f"{_POSTGRES_TEST}/platform_networkle",
    "DATABASE__SYNC_URL": f"{_POSTGRES_TEST}/platform_sync",
    "DATABASE__RAG_URL": f"{_POSTGRES_TEST}/platform_rag",
    "DATABASE__OFFICE_URL": f"{_POSTGRES_TEST}/platform_office",
    "DATABASE__WORKTRACKER_URL": f"{_POSTGRES_TEST}/platform_worktracker",
    "DATABASE__SECRETS_URL": f"{_POSTGRES_TEST}/platform_secrets",
    "DATABASE__TRACING_URL": f"{_POSTGRES_TEST}/platform_tracing",
    "DATABASE__WIKI_URL": f"{_POSTGRES_TEST}/platform_wiki",
    "DATABASE__REALTIME_URL": f"{_POSTGRES_TEST}/platform_realtime",
    "DATABASE__STOCK_URL": f"{_POSTGRES_TEST}/platform_stock",
    "DATABASE__SHOP_URL": f"{_POSTGRES_TEST}/platform_shop",
    "DATABASE__GEO_URL": f"{_POSTGRES_TEST}/platform_geo",
    "DATABASE__REDIS_URL": "redis://localhost:63792/0",
    "TASKS__BROKER_URL": "redis://localhost:63792/1",
    "AUTH__JWT_SECRET_KEY": TEST_HS256_JWT_SECRET,
    "OFFICE__JWT_SECRET": TEST_OFFICE_JWT_SECRET,
    "CALLS__LIVEKIT_URL": "ws://localhost:7890",
    "CALLS__LIVEKIT_API_KEY": "devkey",
    "CALLS__LIVEKIT_API_SECRET": TEST_LIVEKIT_API_SECRET,
    # Без overlay store/model: enabled=false. После bootstrap — overlay включает OpenFGA.
    "OPENFGA__API_URL": "http://127.0.0.1:9093",
    "OPENFGA__ENABLED": "false",
    **_TEST_SERVICE_ENV,
    **load_openfga_test_env_overlay(),
}


def pop_livekit_proxies(env: MutableMapping[str, str]) -> dict[str, str]:
    """The native LiveKit WebSocket transport can proxy loopback despite NO_PROXY."""
    return {
        key: env.pop(key) for key in tuple(env)
        if key.upper() in {"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"}
    }


def clear_external_llm_env(env: MutableMapping[str, str]) -> None:
    """Drop developer connections before installing the stack's own synthetic endpoints."""
    legacy = {
        "TEST_LIVE_CATALOG", "TEST_LIVE_MODEL", "TEST_LIVE_SCOPE", "TEST_FILES_SCOPE", "TEST_LIVE_ROUTES",
        "FILES_LIVE_PROVIDER", "FILES_LIVE_MODEL", "LINNEX_DESKTOP_LIVE_PROVIDERS",
    }
    for key in tuple(env):
        name = key.upper()
        if name in legacy or name == "LLM" or name.startswith("LLM__"):
            del env[key]


def configure_test_process(*, coordinator: bool = False) -> None:
    """Install test endpoints before constructing DI, preserving local proxy exceptions."""
    ensure_local_no_proxy()
    clear_external_llm_env(os.environ)
    os.environ["TESTING"] = "true"
    # Keep only the original switch for live network fixtures and BrowserDi.
    # Ordinary tests still run with HTTP proxying disabled.
    if not coordinator:
        pool = "TEST_DEPLOYMENT_PROXY_ENABLED"
        if pool not in os.environ:
            from core.config.base import BaseSettings

            os.environ[pool] = str(BaseSettings().proxy.enabled).lower()
        _ = os.environ.setdefault("BROWSER__CRAWL_POOL_ENABLED", os.environ[pool])
    for key, value in TEST_DATABASE_ENV.items():
        if coordinator and key == "PROXY__ENABLED":
            # The stack scopes this default per service in build_process_env.
            continue
        if (key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE") or key.startswith("OPENFGA__")
                or (key.startswith("SERVER__") and key.endswith("_SERVICE_URL"))):
            os.environ[key] = value
        else:
            _ = os.environ.setdefault(key, value)
    os.environ["SERVER__DOCUMENT_SERVER_DEV_UPSTREAM_URL"] = os.environ["OFFICE__DOCUMENT_SERVER_PUBLIC_URL"]
