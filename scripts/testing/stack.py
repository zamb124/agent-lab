"""
Супервизор тестового стека сервисов платформы — единственный владелец процессов.

`make test-up` вызывает `test_stack.py up`: параллельно стартует все granian
HTTP-сервисы и TaskIQ-воркеры, параллельно ждёт их readiness и пишет манифест
`/tmp/platform_test_stack.json`. pytest-воркеры процессы не стартуют и не
убивают — фикстуры в `tests/fixtures/services.py` только проверяют готовность.

Команды:
    uv run python -m scripts.testing.stack up
    uv run python -m scripts.testing.stack down
    uv run python -m scripts.testing.stack status

Логи процессов: /tmp/platform_test_stack/<name>.log / <name>.err
"""

from __future__ import annotations

import argparse
import json
import math
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import redis
import redis.exceptions as redis_exceptions

from core.capabilities import (
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityManifest,
    CodeExecutionRequest,
    active_execution_token_public_key_b64,
    execution_token_exp,
    issue_execution_token,
    locked_down_code_sandbox_policy,
)
from core.test_scope import TEST_SCOPE_DEFAULT_ENV, TEST_SCOPE_STATIC_E2E
from core.types import JsonObject, JsonValue, require_json_object, require_json_value
from tests.fixtures.test_database_env import (
    TEST_DATABASE_ENV,
    TEST_LIVEKIT_API_SECRET,
    TEST_OFFICE_JWT_SECRET,
    ensure_local_no_proxy,
    load_openfga_test_env_overlay,
)

# Пробы readiness этого процесса (urlopen к 127.0.0.1) не должны идти через
# внешний HTTP(S)_PROXY шелла — иначе прокси отвечает ошибкой и живой сервис
# считается неготовым. Дочерние процессы получают NO_PROXY из TEST_DATABASE_ENV.
ensure_local_no_proxy()

STACK_MANIFEST_PATH = Path("/tmp/platform_test_stack.json")
STACK_LOG_DIR = Path("/tmp/platform_test_stack")
# OSM-экстракт geo_worker в тестовом стеке: реальный pyosmium-парс фикстуры,
# продовый путь file:// без гигабайтных загрузок.
_MICRO_OSM_FIXTURE = (
    Path(__file__).resolve().parents[2] / "tests" / "geo" / "fixtures" / "micro.osm"
)
# Vector-tiles ассеты тестового стека: basemap.pmtiles + fonts/ + sprites/.
_TILES_FIXTURE = (
    Path(__file__).resolve().parents[2] / "tests" / "geo" / "fixtures" / "tiles"
)
BASELINE_PYTEST_WORKERS = 10
# Parallel spawn of granian + TaskIQ: import under ~100 processes takes ~2 min.
# 90–120 s expire while late processes are still importing.
# На перегруженной машине (игры, рендер) импорты не укладываются — таймаут
# поднимается через TEST_STACK_READINESS_TIMEOUT_SEC.
STACK_READINESS_TIMEOUT_SEC = float(
    os.environ.get("TEST_STACK_READINESS_TIMEOUT_SEC", "180")
)

_TASKIQ_REDIS_URL = "redis://localhost:63792/1"
_TASKIQ_CONSUMER_GROUP = "taskiq"

# Общие env переменные для всех сервисов стека (те же БД, что в conftest и миграциях).
COMMON_TEST_ENV: dict[str, str] = {
    **TEST_DATABASE_ENV,
    "TESTING": "true",
    "PYTHONUNBUFFERED": "1",
    # Статический scope для запросов без X-Test-Scope (браузер/Electron в E2E-фазах -n0).
    TEST_SCOPE_DEFAULT_ENV: TEST_SCOPE_STATIC_E2E,
    "DATABASE__REDIS_URL": "redis://localhost:63792/0",
    "TASKS__BROKER_URL": "redis://localhost:63792/1",
    # DevInterServiceProxy: браузер на :9021 с путём /flows/... → flows_service_url (см. integrations.mdc).
    "SERVER__ENV": "test",
    "SERVER__DEFAULT_TENANT_ID": "test_tenant",
    "SERVER__FLOWS_SERVICE_URL": "http://localhost:9001",
    "SERVER__RAG_SERVICE_URL": "http://localhost:9002",
    "SERVER__CRM_SERVICE_URL": "http://localhost:9003",
    "SERVER__FRONTEND_SERVICE_URL": "http://localhost:9004",
    "SERVER__SYNC_SERVICE_URL": "http://localhost:9005",
    "SERVER__SEARCH_SERVICE_URL": "http://localhost:9010",
    "SERVER__VOICE_SERVICE_URL": "http://localhost:9015",
    "SERVER__PROVIDER_LITSERVE_SERVICE_URL": "http://localhost:9014",
    "SERVER__CAPABILITY_GATEWAY_SERVICE_URL": "http://127.0.0.1:9016",
    "SERVER__CODE_RUNNER_PYTHON_SERVICE_URL": "http://localhost:9017",
    "SERVER__CODE_RUNNER_NODE_SERVICE_URL": "http://localhost:9018",
    "SERVER__CODE_RUNNER_GO_SERVICE_URL": "http://localhost:9019",
    "SERVER__CODE_RUNNER_CSHARP_SERVICE_URL": "http://localhost:9020",
    "SERVER__WORKTRACKER_SERVICE_URL": "http://localhost:9021",
    "SERVER__SECRETS_SERVICE_URL": "http://localhost:9022",
    "SERVER__SHOP_SERVICE_URL": "http://localhost:9027",
    "SERVER__SCHEDULER_SERVICE_URL": "http://localhost:9006",
    "SERVER__OFFICE_SERVICE_URL": "http://localhost:9008",
    "OFFICE__JWT_SECRET": TEST_OFFICE_JWT_SECRET,
    "OFFICE__DOCUMENT_SERVER_PUBLIC_URL": "http://localhost:18088",
    "OFFICE__CALLBACK_PUBLIC_BASE_URL": "http://host.docker.internal:9008",
    "SERVER__DOCUMENT_SERVER_DEV_UPSTREAM_URL": "http://localhost:18088",
    "VOICE__STT__PROVIDER": "mock",
    "VOICE__STT__MOCK_TRANSCRIPT_TEXT": "Тестовая транскрипция sync worker",
    "CALLS__LIVEKIT_URL": "ws://localhost:7890",
    "CALLS__LIVEKIT_PUBLIC_URL": "http://localhost:7890",
    "CALLS__LIVEKIT_API_KEY": "devkey",
    "CALLS__LIVEKIT_API_SECRET": TEST_LIVEKIT_API_SECRET,
    # Реальный GreenMail MTA (docker-compose): IMAPS-cert — self-signed из образа,
    # PEM закоммичен в tests/certs/greenmail-test-ca.pem; hostname-check off,
    # потому что CN серта не содержит localhost (цепочка всё равно верифицируется).
    "MAIL__TLS__EXTRA_CA_FILE": str(
        Path(__file__).resolve().parents[2] / "tests/certs/greenmail-test-ca.pem"
    ),
    "MAIL__TLS__CHECK_HOSTNAME": "false",
    "S3__ENABLED": "true",
    "S3__ENDPOINT_URL": "http://localhost:19002",
    "S3__BUCKET_NAME": "test-bucket",
    "S3__ACCESS_KEY_ID": "s3admin",
    "S3__SECRET_ACCESS_KEY": "s3admin",
    "S3__REGION_NAME": "us-east-1",
    "S3__PROVIDER": "seaweedfs",
    "S3__PATH_STYLE": "true",
    "PUSH__ENABLED": "true",
    "PUSH__VAPID_PUBLIC_KEY": "BP1OB4uP0WSgQqumAOefg1PdsN9S7qA1-UK26qjSPa11ylB1HgbcrVi6peEUkhkdfrADeTa_dwypXYiucfbu3JQ",
    "PUSH__VAPID_PRIVATE_KEY": "lwzkecdrLZYcyUVhYUQuAnXYk92xup132qCCk5BtUEs",
    "PUSH__VAPID_EMAIL": "test@linnex.io",
    "RAG__ENABLED": "true",
    "RAG__DEFAULT_PROVIDER": "pgvector",
    "RAG__PROVIDERS__PGVECTOR__ENABLED": "true",
    "RAG__EMBEDDING__PROVIDER": "provider_litserve",
    "RAG__EMBEDDING__API__MODEL": "qwen/qwen3-embedding-0.6b",
    "RAG__EMBEDDING__API__DIMENSION": "1024",
    "RAG__EMBEDDING__API__MRL_OUTPUT_DIMENSION": "1024",
    "LLM__OPENROUTER__API_KEY": "sk-test-key",
    # Геокодинг провайдера — эмулятор Nominatim стека (не внешний OSM):
    # неизвестный адрес → [] → address_unverifiable, "lat,lng" → точка.
    "GEOCODING__NOMINATIM_BASE_URL": "http://127.0.0.1:18098",
    "SERVER__GEO_SERVICE_URL": "http://127.0.0.1:9028",
    # DownloadService ФИАС — эмулятор стека (не внешний fias.nalog.ru).
    "GAR_INFO_URL": "http://127.0.0.1:18101/WebServices/Public",
    # Observability-бэкенды в стеке отсутствуют: flows logs/traces ops ждут
    # *_failed (unavailable), а не пустой succeeded от чужого dev-стека
    # на localhost:3100/3200. Порт 1 — гарантированный ConnectError.
    "LOGGING__LOKI_URL": "http://127.0.0.1:1/loki/api/v1/push",
    "LOGGING__LOKI_QUERY_URL": "http://127.0.0.1:1",
    "TRACING__TEMPO_HTTP_URL": "http://127.0.0.1:1",
}


@dataclass(frozen=True)
class GranianService:
    """HTTP-сервис стека: granian + ASGI app + readiness по /health."""

    name: str
    app_path: str
    port: int
    readiness_timeout: float
    env: dict[str, str] = field(default_factory=dict)
    readiness_path: str = "/health"
    workers: int = 1


@dataclass(frozen=True)
class TaskiqWorkerService:
    """TaskIQ-воркер стека: readiness — живой consumer в группе taskiq стрима."""

    name: str
    worker_module: str
    stream_name: str
    workers: int
    readiness_timeout: float
    env: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ExternalReadiness:
    """Внешний процесс (docker-compose), для которого стек только ждёт readiness."""

    name: str
    url: str
    readiness_timeout: float


def _bootstrap_parent_test_env() -> None:
    """Probe-токены подписываются в родительском процессе test_stack — env как у дочерних сервисов."""
    import core.config.base

    os.environ.setdefault("TESTING", "true")
    for key, value in TEST_DATABASE_ENV.items():
        os.environ.setdefault(key, value)
    core.config.base._settings_instance = None


def default_pytest_workers() -> int:
    """xdist-воркеров по ресурсам машины: min(BASELINE, cpu-бюджет, ram_gb//4), минимум 2.

    cpu//2 — половина ядер остаётся стеку granian/TaskIQ/Docker/IDE. Под coverage
    (TEST_COVERAGE=1) воркер жрёт ~1.5-2 ядра — cpu//3, иначе connect() к сервисам
    и docker-портам вылетает за клиентский таймаут от CPU starvation. ram_gb//4 —
    пик RSS воркера ~1GB (импорт платформы), иначе swap. Больше BASELINE машина
    тоже не получает: таймаут-политика набрана под -n10.
    """
    cpu = os.process_cpu_count() or os.cpu_count() or 4
    cpu_budget = 3 if os.environ.get("TEST_COVERAGE") == "1" else 2
    bounds = [cpu // cpu_budget]
    try:
        ram_gb = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / (1 << 30)
    except (ValueError, OSError, AttributeError):
        ram_gb = 0
    if ram_gb > 0:
        bounds.append(int(ram_gb) // 4)
    return max(2, min(BASELINE_PYTEST_WORKERS, *bounds))


def resolve_pytest_workers() -> int:
    raw = os.environ.get("WORKERS", "").strip()
    if raw == "" or raw == "auto":
        return default_pytest_workers()
    return int(raw)


BASELINE_UI_E2E_WORKERS = 8


def default_ui_e2e_workers() -> int:
    """xdist-воркеров UI E2E по ресурсам машины: min(8, cpu//2, ram_gb//3), минимум 2.

    UI-воркер — это pytest-процесс + отдельный Chromium (~2-3GB RSS на пару
    под нагрузкой), поэтому ram-бюджет жёстче, чем у unit-воркеров (//4 там,
    //3 здесь — браузер тяжелее платформенного импорта). cpu//2 оставляет
    половину ядер стеку granian/TaskIQ/Docker. Выше BASELINE машина не
    получает: --dist=loadfile таймаут-политика набрана под -n5..-n8.
    """
    cpu = os.process_cpu_count() or os.cpu_count() or 4
    bounds = [cpu // 2]
    try:
        ram_gb = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / (1 << 30)
    except (ValueError, OSError, AttributeError):
        ram_gb = 0
    if ram_gb > 0:
        bounds.append(int(ram_gb) // 3)
    return max(2, min(BASELINE_UI_E2E_WORKERS, *bounds))


def stack_scale_factor(pytest_workers: int | None = None) -> float:
    workers = pytest_workers if pytest_workers is not None else resolve_pytest_workers()
    if workers <= BASELINE_PYTEST_WORKERS:
        return 1.0
    return workers / BASELINE_PYTEST_WORKERS


def scale_stack_workers(baseline: int, pytest_workers: int | None = None) -> int:
    workers = pytest_workers if pytest_workers is not None else resolve_pytest_workers()
    if workers <= BASELINE_PYTEST_WORKERS:
        return baseline
    return max(baseline, math.ceil(baseline * workers / BASELINE_PYTEST_WORKERS))


def stress_profile_enabled() -> bool:
    return os.environ.get("TEST_STACK_PROFILE", "").strip().lower() == "stress"


def _positive_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = int(raw)
    if value < 1:
        raise ValueError(f"{name} must be >= 1, got {value}")
    return value


def service_worker_count(
    service_name: str,
    baseline: int,
    pytest_workers: int | None = None,
    *,
    stress_default: int | None = None,
) -> int:
    """Worker count with explicit stress-profile override; default profile is unchanged."""
    if not stress_profile_enabled():
        return scale_stack_workers(baseline, pytest_workers)
    return _positive_int_env(
        f"STRESS_{service_name.upper()}_WORKERS",
        stress_default if stress_default is not None else baseline,
    )


def _scaled_code_runner_python_workers(pytest_workers: int | None = None) -> int:
    # Каждый granian worker — отдельный процесс со своими пулами и event loop.
    # Параллельных code-exec вызовов не больше pytest-воркеров; baseline 12×4=48
    # процессов на 14 ядрах — чистая перепровизия: CPU starvation и swap.
    return service_worker_count(
        "code_runner_python", 6, pytest_workers, stress_default=4
    )


def _test_flows_worker_concurrency(pytest_workers: int | None = None) -> int:
    """Параллельные process_flow_task: OCC ledger per-session, не глобальный lock.

    Раньше при WORKERS>1 оставляли 1 consumer «против гонок projection hash».
    Это сериализовало все A2A (включая CRM note-analyze) в одну очередь: под
    -n10 SendMessage collect ждёт, пока единственный worker доест чужие графы,
    CRM-задача остаётся running без error до poll 90 с. Hash mismatch —
    per session_id; разные context_id не делят head. Baseline 8.
    """
    if stress_profile_enabled():
        return _positive_int_env("STRESS_FLOWS_WORKER_CONSUMERS", 32)
    return scale_stack_workers(8, pytest_workers)


def build_granian_services(pytest_workers: int | None = None) -> tuple[GranianService, ...]:
    code_runner_workers = _scaled_code_runner_python_workers(pytest_workers)
    return (
    GranianService(
        name="secrets",
        app_path="apps.secrets.main:app",
        port=9022,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        workers=scale_stack_workers(3, pytest_workers),
    ),
    GranianService(
        name="flows",
        app_path="apps.flows.main:app",
        port=9001,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        workers=service_worker_count("flows", 10, pytest_workers, stress_default=16),
        env={"LLM_PROXY_USE_MOCK_AUTO": "1"},
    ),
    GranianService(name="rag", app_path="apps.rag.main:app", port=9002, readiness_timeout=STACK_READINESS_TIMEOUT_SEC),
    GranianService(
        name="crm",
        app_path="apps.crm.main:app",
        port=9003,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        workers=service_worker_count("crm", 6, pytest_workers, stress_default=8),
    ),
    GranianService(
        name="frontend",
        app_path="apps.frontend.main:app",
        port=9004,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        env={
            "HOSTNAME": "frontend-e2e-pod",
        },
    ),
    GranianService(name="sync", app_path="apps.sync.main:app", port=9005, readiness_timeout=STACK_READINESS_TIMEOUT_SEC),
    GranianService(name="office", app_path="apps.office.main:app", port=9008, readiness_timeout=STACK_READINESS_TIMEOUT_SEC),
    GranianService(
        name="search",
        app_path="apps.search.main:app",
        port=9010,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        workers=scale_stack_workers(2, pytest_workers),
        env={
            "SEARCH__TINYFISH__API_KEY": "",
            "SEARCH__TINYFISH__ENABLED": "false",
            "SEARCH__LINKUP__API_KEY": "",
            "SEARCH__LINKUP__ENABLED": "false",
            "SEARCH__SERPER__API_KEY": "",
            "SEARCH__SERPER__ENABLED": "false",
            "SEARCH__PROVIDER_STATE_KEY_PREFIX": "test:search:providers:stack",
            "SEARCH__UNAVAILABLE_TTL_SECONDS": "30",
            "CRAWL__BOOTSTRAP_TRANCO_ON_EMPTY": "false",
        },
    ),
    GranianService(
        name="provider_litserve",
        app_path="apps.provider_litserve.main:app",
        port=9014,
        readiness_timeout=max(240.0, STACK_READINESS_TIMEOUT_SEC),
        env={
            "PROVIDER_LITSERVE__INFRA__BACKEND": "placeholder",
            "PROVIDER_LITSERVE__INFRA__ACCELERATOR": "cpu",
            "PROVIDER_LITSERVE__INFRA__EMBEDDING_ACCELERATOR": "cpu",
            "PROVIDER_LITSERVE__INFRA__RERANK_ACCELERATOR": "cpu",
            "PROVIDER_LITSERVE__INFRA__GATEWAY_PORT": "9014",
        },
    ),
    GranianService(name="voice", app_path="apps.voice.main:app", port=9015, readiness_timeout=STACK_READINESS_TIMEOUT_SEC),
    GranianService(
        name="capability_gateway",
        app_path="apps.capability_gateway.main:app",
        port=9016,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        workers=service_worker_count("capability_gateway", 4, pytest_workers, stress_default=8),
    ),
    GranianService(
        name="code_runner_python",
        app_path="apps.code_runner_python.main:app",
        port=9017,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        workers=code_runner_workers,
        env={
            "CODE_RUNNER__PYTHON_WORKERS": str(code_runner_workers),
            **(
                {
                    "CODE_RUNNER__PYTHON_MAX_CONCURRENT": os.environ.get(
                        "STRESS_CODE_RUNNER_PYTHON_MAX_CONCURRENT", "16"
                    )
                }
                if stress_profile_enabled()
                else {}
            ),
        },
    ),
    GranianService(
        name="code_runner_node",
        app_path="apps.code_runner_node.main:app",
        port=9018,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        workers=code_runner_workers,
        env={
            "CODE_RUNNER__NODE_WORKERS": str(code_runner_workers),
            **(
                {
                    "CODE_RUNNER__NODE_MAX_CONCURRENT": os.environ.get(
                        "STRESS_CODE_RUNNER_NODE_MAX_CONCURRENT", "16"
                    )
                }
                if stress_profile_enabled()
                else {}
            ),
        },
    ),
    GranianService(
        name="code_runner_go",
        app_path="apps.code_runner_go.main:app",
        port=9019,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        workers=code_runner_workers,
        env={
            "CODE_RUNNER__GO_WORKERS": str(code_runner_workers),
            **(
                {
                    "CODE_RUNNER__GO_MAX_CONCURRENT": os.environ.get(
                        "STRESS_CODE_RUNNER_GO_MAX_CONCURRENT", "8"
                    )
                }
                if stress_profile_enabled()
                else {}
            ),
        },
    ),
    GranianService(
        name="code_runner_csharp",
        app_path="apps.code_runner_csharp.main:app",
        port=9020,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        workers=code_runner_workers,
        env={
            "CODE_RUNNER__CSHARP_WORKERS": str(code_runner_workers),
            **(
                {
                    "CODE_RUNNER__CSHARP_MAX_CONCURRENT": os.environ.get(
                        "STRESS_CODE_RUNNER_CSHARP_MAX_CONCURRENT", "8"
                    )
                }
                if stress_profile_enabled()
                else {}
            ),
        },
    ),
    GranianService(
        name="worktracker",
        app_path="apps.worktracker.main:app",
        port=9021,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="scheduler",
        app_path="apps.scheduler.main:app",
        port=9006,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="wiki",
        app_path="apps.wiki.main:app",
        port=9023,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="guest_runtime",
        app_path="apps.guest_runtime.main:app",
        port=9024,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        env={
            "GUEST_RUNTIME__EXECUTOR": "inprocess",
            "GUEST_RUNTIME__MAX_LEASES_PER_COMPANY": "32",
            "GUEST_RUNTIME__MAX_LEASES_CLUSTER": "128",
        },
    ),
    GranianService(
        name="realtime",
        app_path="apps.realtime.main:app",
        port=9025,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="stock",
        app_path="apps.stock.main:app",
        port=9026,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="shop",
        app_path="apps.shop.main:app",
        port=9027,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        env={
            # Витрины резолвятся по <slug>.lvh.me — публичный wildcard DNS на 127.0.0.1,
            # зеркало продового <slug>.linnex.io без правки /etc/hosts.
            "STOREFRONT_DOMAIN_SUFFIX": "lvh.me",
            "AGGREGATOR_HOST": "shop.lvh.me",
            # Сюит создаёт заказы с одного IP (127.0.0.1); прод-лимит 10/мин иначе
            # даёт флаки 429 посреди прогона. Лимитер покрыт доменным тестом.
            "ORDER_RATE_LIMIT_PER_MINUTE": "1000",
        },
    ),
    GranianService(
        name="geo",
        app_path="apps.geo.main:app",
        port=9028,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        env={
            # Векторные тайлы тестового стека — коммиченные фикстуры
            # (синтетический pmtiles + glyph/sprite), без внешних загрузок.
            "TILES_DIR": str(_TILES_FIXTURE),
        },
    ),
    GranianService(
        name="nominatim",
        app_path="tests.fixtures.nominatim_emulator.app:app",
        port=18098,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="osm_extract",
        app_path="tests.fixtures.osm_extract_emulator.app:app",
        port=18099,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="gar",
        app_path="tests.fixtures.gar_emulator.app:app",
        port=18101,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="nspd",
        app_path="tests.fixtures.nspd_emulator.app:app",
        port=18102,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="datamos",
        app_path="tests.fixtures.datamos_emulator.app:app",
        port=18103,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="replication",
        app_path="tests.fixtures.replication_emulator.app:app",
        port=18104,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
)


def build_taskiq_worker_services(pytest_workers: int | None = None) -> tuple[TaskiqWorkerService, ...]:
    return (
    TaskiqWorkerService(
        name="flows_worker",
        worker_module="apps.flows.worker:worker_app",
        stream_name="flows_worker",
        workers=_test_flows_worker_concurrency(pytest_workers),
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    TaskiqWorkerService(
        name="rag_worker",
        worker_module="apps.rag.worker:worker_app",
        stream_name="rag",
        workers=1,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    TaskiqWorkerService(
        name="search_worker",
        worker_module="apps.search.worker:worker_app",
        stream_name="search",
        workers=scale_stack_workers(2, pytest_workers),
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        env={
            "CRAWL__MIN_EXTRACT_CHARS": "50",
            "CRAWL__BOOTSTRAP_TRANCO_ON_EMPTY": "false",
        },
    ),
    TaskiqWorkerService(
        name="sync_worker",
        worker_module="apps.sync.worker:worker_app",
        stream_name="sync",
        workers=scale_stack_workers(2, pytest_workers),
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        env={
            "SERVER__SYNC_SERVICE_URL": "http://127.0.0.1:9005",
            "CALLS__SPEECH_TO_CHAT__SEGMENT_SECONDS": "2",
            "CALLS__SPEECH_TO_CHAT__POLL_INITIAL_DELAY_SECONDS": "0.5",
            "CALLS__SPEECH_TO_CHAT__POLL_INTERVAL_SECONDS": "1",
        },
    ),
    TaskiqWorkerService(
        name="crm_worker",
        worker_module="apps.crm.worker:worker_app",
        stream_name="crm",
        workers=scale_stack_workers(8, pytest_workers),
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    TaskiqWorkerService(
        name="crm_summary_worker",
        worker_module="apps.crm.worker_summary:worker_app",
        stream_name="crm_summary",
        workers=scale_stack_workers(2, pytest_workers),
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    TaskiqWorkerService(
        name="idle_worker",
        worker_module="apps.idle.worker:worker_app",
        stream_name="idle",
        workers=2,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    TaskiqWorkerService(
        name="shop_worker",
        worker_module="apps.shop.worker:worker_app",
        stream_name="shop",
        workers=1,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        env={
            "STOREFRONT_DOMAIN_SUFFIX": "lvh.me",
            "AGGREGATOR_HOST": "shop.lvh.me",
        },
    ),
    TaskiqWorkerService(
        name="geo_worker",
        worker_module="apps.geo.worker:worker_app",
        stream_name="geo",
        workers=1,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        env={
            # Бутстрап-импорт пустого справочника — микро-экстракт из репо:
            # реальный pyosmium-парс за секунды, без внешней сети.
            "OSM_EXTRACT_URLS": json.dumps(
                [f"file://{_MICRO_OSM_FIXTURE}"]
            ),
        },
    ),
    TaskiqWorkerService(
        name="a2a_push_worker",
        worker_module="apps.idle.worker_a2a_push:worker_app",
        stream_name="a2a_push",
        workers=1,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    )


def _stack_capacity_snapshot(
    granian_services: tuple[GranianService, ...],
    taskiq_services: tuple[TaskiqWorkerService, ...],
) -> dict[str, int]:
    capacity: dict[str, int] = {}
    for service in granian_services:
        capacity[service.name] = service.workers
    for service in taskiq_services:
        capacity[service.name] = service.workers
    return capacity


EXTERNAL_READINESS: tuple[ExternalReadiness, ...] = (
    ExternalReadiness(
        name="test-a2a-agent",
        url="http://localhost:18052/health",
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    ExternalReadiness(
        name="greenmail",
        url="http://localhost:38080/api/service/readiness",
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
)


def _build_process_env(service_env: dict[str, str], *, service_name: str = "") -> dict[str, str]:
    if service_name.startswith("code_runner_"):
        runner_env: dict[str, str] = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", "/tmp"),
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            **(
                {"PYTHON_GIL": os.environ["PYTHON_GIL"]}
                if "PYTHON_GIL" in os.environ
                else {}
            ),
            "PYTHONUNBUFFERED": "1",
            "TESTING": "true",
            "SERVER__ENV": "test",
            "SERVER__CAPABILITY_GATEWAY_SERVICE_URL": COMMON_TEST_ENV[
                "SERVER__CAPABILITY_GATEWAY_SERVICE_URL"
            ],
            "TRACING__POSTGRES_ENABLED": "false",
            "TRACING__TEMPO_ENABLED": "false",
            "CODE_RUNNER__EXECUTION_TOKEN_PUBLIC_KEY": active_execution_token_public_key_b64(),
            "NO_PROXY": TEST_DATABASE_ENV["NO_PROXY"],
            "no_proxy": TEST_DATABASE_ENV["no_proxy"],
            **service_env,
        }
        for passthrough_key in ("DOTNET_ROOT", "GOROOT", "GOPATH", "UV_PYTHON_INSTALL_DIR"):
            val = os.environ.get(passthrough_key)
            if val:
                runner_env[passthrough_key] = val
        return runner_env
    process_env: dict[str, str] = {
        **os.environ,
        **COMMON_TEST_ENV,
        **load_openfga_test_env_overlay(),
        **service_env,
    }
    process_env.pop("PYTEST_XDIST_WORKER", None)
    process_env.pop("PYTEST_XDIST_WORKER_COUNT", None)
    return process_env


def _granian_command(service: GranianService) -> list[str]:
    return [
        sys.executable,
        "-m",
        "granian",
        "--interface",
        "asgi",
        service.app_path,
        "--host",
        "127.0.0.1",
        "--port",
        str(service.port),
        "--http",
        "auto",
        "--ws",
        "--workers",
        str(service.workers),
        "--runtime-threads",
        "1",
        "--log-level",
        "error",
        "--no-access-log",
    ]


def _taskiq_command(service: TaskiqWorkerService) -> list[str]:
    return [
        sys.executable,
        "-m",
        "taskiq",
        "worker",
        service.worker_module,
        "-w",
        str(service.workers),
    ]


def _log_paths(name: str) -> tuple[Path, Path]:
    STACK_LOG_DIR.mkdir(parents=True, exist_ok=True)
    return STACK_LOG_DIR / f"{name}.log", STACK_LOG_DIR / f"{name}.err"


def _tail_file(path: Path, lines: int = 40) -> str:
    if not path.exists():
        return "(нет файла)"
    content = path.read_text(encoding="utf-8", errors="replace")
    return "\n".join(content.splitlines()[-lines:]) or "(пусто)"


def _http_ready(url: str) -> bool:
    try:
        with urlopen(url, timeout=1.0) as response:
            return 200 <= response.status < 300
    except (HTTPError, URLError, TimeoutError, OSError):
        return False


def _http_get_json(url: str, *, timeout_seconds: float) -> JsonValue:
    with urlopen(url, timeout=timeout_seconds) as response:
        status_code = int(response.status)
        if status_code < 200 or status_code >= 300:
            raise HTTPError(url, status_code, response.reason, response.headers, None)
        return require_json_value(json.loads(response.read().decode("utf-8")), field_name="response")


def _http_post_json(url: str, payload: JsonObject, *, timeout_seconds: float) -> JsonValue:
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Request-Id": "test-stack-probe",
            "X-Trace-Id": "test-stack-probe-trace",
        },
        method="POST",
    )
    with urlopen(request, timeout=timeout_seconds) as response:
        status_code = int(response.status)
        if status_code < 200 or status_code >= 300:
            raise HTTPError(url, status_code, response.reason, response.headers, None)
        return require_json_value(json.loads(response.read().decode("utf-8")), field_name="response")


def _probe_capability_gateway_manifest() -> str | None:
    url = "http://127.0.0.1:9016/capability-gateway/api/v1/capabilities/manifest"
    try:
        payload = require_json_object(
            _http_get_json(url, timeout_seconds=10.0),
            field_name="capability_gateway_manifest",
        )
        if "version" not in payload:
            return f"capability_gateway manifest probe: unexpected payload {payload!r}"
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return f"capability_gateway manifest probe failed: {exc}"
    return None


def _probe_code_runner_python_execute() -> str | None:
    claims = CapabilityExecutionTokenClaims(
        company_id="system",
        user_id="test_stack_probe_user",
        flow_id="test_stack_probe_flow",
        branch_id="main",
        session_id="test_stack_probe_flow:test_stack_probe_context",
        task_id="test_stack_probe_task",
        context_id="test_stack_probe_context",
        channel="a2a",
        request_id="test-stack-code-runner-probe",
        exp=execution_token_exp(300),
    )
    wall_time_limit_seconds = 30
    request = CodeExecutionRequest(
        kind="node",
        language="python",
        code='async def run(args, state):\n    return {"probe": "ok"}\n',
        entrypoint=None,
        wall_time_limit_seconds=wall_time_limit_seconds,
        sandbox=locked_down_code_sandbox_policy(
            wall_time_limit_seconds=wall_time_limit_seconds,
            cpu_time_limit_seconds=wall_time_limit_seconds,
            memory_limit_mb=256,
            filesystem_limit_mb=64,
            stdout_stderr_limit_bytes=1_048_576,
        ),
        args={},
        state={},
        context=CapabilityExecutionContext(
            execution_token=issue_execution_token(claims),
            company_id=claims.company_id,
            user_id=claims.user_id,
            flow_id=claims.flow_id,
            branch_id=claims.branch_id,
            session_id=claims.session_id,
            task_id=claims.task_id,
            context_id=claims.context_id,
            channel=claims.channel,
            request_id=claims.request_id,
            trace_id="test-stack-code-runner-probe-trace",
        ),
        capability_manifest=CapabilityManifest(version="test-stack-probe", capabilities=[]),
    )
    url = "http://127.0.0.1:9017/code-runner-python/api/v1/execute"
    try:
        payload = require_json_object(
            _http_post_json(url, request.model_dump(mode="json"), timeout_seconds=30.0),
            field_name="code_runner_execute_response",
        )
        if payload.get("status") != "completed":
            return f"code_runner_python execute probe failed: {payload!r}"
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return f"code_runner_python execute probe failed: {exc}"
    return None


def _warm_sandbox_caches() -> list[str]:
    """Прогрев sandbox-кэшей code-runner'ов до pytest: npm/pip install под flock
    здесь идёт один раз серийно — в параллельных тестах только fast-path,
    иначе первый попавшийся тест держит лок минуты, а остальные висят в setup."""
    from apps.code_runner_node.services.executor import ensure_node_sandbox_modules
    from apps.code_runner_python.services.executor import ensure_python_sandbox_site

    errors: list[str] = []
    for name, ensure in (
        ("python_sandbox_site", ensure_python_sandbox_site),
        ("node_sandbox_modules", ensure_node_sandbox_modules),
    ):
        try:
            ensure()
        except Exception as exc:  # noqa: BLE001 — сбор ошибок для отчёта стека
            errors.append(f"sandbox cache {name}: {exc}")
    return errors


def _run_sandbox_execute_probes() -> list[str]:
    # Backoff до ~60s суммарно: под memory pressure сервисы биндят порт десятки
    # секунд после readiness-сигнала, односекундный ретрай не покрывает реальный boot.
    errors: list[str] = []
    delays = (1.0, 2.0, 4.0, 8.0, 12.0, 16.0)
    for attempt, delay in enumerate(delays):
        if attempt > 0:
            time.sleep(delay)
        errors = []
        for probe in (_probe_capability_gateway_manifest, _probe_code_runner_python_execute):
            failure = probe()
            if failure is not None:
                errors.append(failure)
        if not errors:
            return []
    return errors


def _redis_client(redis_url: str) -> redis.Redis:
    parsed = urlparse(redis_url)
    if parsed.hostname is None or parsed.port is None:
        raise ValueError(f"Некорректный Redis URL: {redis_url}")
    db_part = parsed.path.lstrip("/")
    return redis.Redis(
        host=parsed.hostname,
        port=parsed.port,
        db=int(db_part) if db_part else 0,
        decode_responses=True,
    )


def _taskiq_stream_ready(client: redis.Redis, stream_name: str) -> bool:
    """Consumer группы taskiq подключился к стриму — воркер реально слушает очередь."""
    if not client.exists(stream_name):
        return False
    try:
        groups_response = client.xinfo_groups(stream_name)
    except redis_exceptions.ResponseError:
        return False
    if not isinstance(groups_response, list):
        raise TypeError(f"XINFO GROUPS вернул не list: {type(groups_response)!r}")
    for group in groups_response:
        if not isinstance(group, dict):
            raise TypeError(f"XINFO GROUPS элемент не dict: {type(group)!r}")
        if str(group.get("name")) != _TASKIQ_CONSUMER_GROUP:
            continue
        consumers_raw = group.get("consumers")
        if consumers_raw is None:
            raise ValueError(f"XINFO GROUPS group {_TASKIQ_CONSUMER_GROUP!r} missing consumers")
        return int(consumers_raw) >= 1
    return False


@dataclass
class StackProcess:
    name: str
    kind: str
    pid: int
    port: int | None
    stream_name: str | None
    log_file: str
    err_file: str


def _spawn_granian(service: GranianService) -> tuple[subprocess.Popen[bytes], StackProcess]:
    log_path, err_path = _log_paths(service.name)
    log_handle = open(log_path, "w", buffering=1, encoding="utf-8", errors="replace")
    err_handle = open(err_path, "w", buffering=1, encoding="utf-8", errors="replace")
    process = subprocess.Popen(
        _granian_command(service),
        stdout=log_handle,
        stderr=err_handle,
        env=_build_process_env(service.env, service_name=service.name),
        start_new_session=True,
    )
    return process, StackProcess(
        name=service.name,
        kind="granian",
        pid=process.pid,
        port=service.port,
        stream_name=None,
        log_file=str(log_path),
        err_file=str(err_path),
    )


def _spawn_taskiq(service: TaskiqWorkerService) -> tuple[subprocess.Popen[bytes], StackProcess]:
    log_path, err_path = _log_paths(service.name)
    log_handle = open(log_path, "w", buffering=1, encoding="utf-8", errors="replace")
    err_handle = open(err_path, "w", buffering=1, encoding="utf-8", errors="replace")
    process = subprocess.Popen(
        _taskiq_command(service),
        stdout=log_handle,
        stderr=err_handle,
        env=_build_process_env(service.env),
        start_new_session=True,
    )
    return process, StackProcess(
        name=service.name,
        kind="taskiq",
        pid=process.pid,
        port=None,
        stream_name=service.stream_name,
        log_file=str(log_path),
        err_file=str(err_path),
    )


def _wait_granian_ready(
    service: GranianService, process: subprocess.Popen[bytes], cancel: threading.Event
) -> str | None:
    """None если сервис готов, иначе текст ошибки."""
    url = f"http://127.0.0.1:{service.port}{service.readiness_path}"
    deadline = time.monotonic() + service.readiness_timeout
    while time.monotonic() < deadline and not cancel.is_set():
        exit_code = process.poll()
        if exit_code is not None:
            log_path, err_path = _log_paths(service.name)
            return (
                f"{service.name}: процесс завершился (exit_code={exit_code}) до readiness.\n"
                f"stderr tail:\n{_tail_file(err_path)}\n"
                f"stdout tail:\n{_tail_file(log_path)}"
            )
        if _http_ready(url):
            return None
        time.sleep(0.25)
    if cancel.is_set():
        return f"{service.name}: readiness прерван"
    log_path, err_path = _log_paths(service.name)
    return (
        f"{service.name}: readiness {url} не прошёл за {service.readiness_timeout}s.\n"
        f"stderr tail:\n{_tail_file(err_path)}\n"
        f"stdout tail:\n{_tail_file(log_path)}"
    )


def _wait_taskiq_ready(
    service: TaskiqWorkerService, process: subprocess.Popen[bytes], cancel: threading.Event
) -> str | None:
    client = _redis_client(_TASKIQ_REDIS_URL)
    deadline = time.monotonic() + service.readiness_timeout
    try:
        while time.monotonic() < deadline and not cancel.is_set():
            exit_code = process.poll()
            if exit_code is not None:
                log_path, err_path = _log_paths(service.name)
                return (
                    f"{service.name}: процесс завершился (exit_code={exit_code}) до readiness.\n"
                    f"stderr tail:\n{_tail_file(err_path)}\n"
                    f"stdout tail:\n{_tail_file(log_path)}"
                )
            if _taskiq_stream_ready(client, service.stream_name):
                return None
            time.sleep(0.25)
        if cancel.is_set():
            return f"{service.name}: readiness прерван"
        log_path, err_path = _log_paths(service.name)
        return (
            f"{service.name}: consumer taskiq не появился в стриме {service.stream_name!r} "
            f"за {service.readiness_timeout}s.\n"
            f"stderr tail:\n{_tail_file(err_path)}\n"
            f"stdout tail:\n{_tail_file(log_path)}"
        )
    finally:
        client.close()


def _wait_external_ready(external: ExternalReadiness, cancel: threading.Event) -> str | None:
    deadline = time.monotonic() + external.readiness_timeout
    while time.monotonic() < deadline and not cancel.is_set():
        if _http_ready(external.url):
            return None
        time.sleep(0.5)
    if cancel.is_set():
        return f"{external.name}: readiness прерван"
    return f"{external.name}: readiness {external.url} не прошёл за {external.readiness_timeout}s (docker-compose)."


def _terminate_process_group(pid: int, *, graceful_timeout: float = 3.0) -> None:
    # Спавн с start_new_session=True: pgid == pid лидера. После смерти лидера
    # getpgid(pid) уже не вызвать, а группа живёт без него (orphaned workers) —
    # поэтому pgid берём как pid, а жизнь группы проверяем killpg(pgid, 0).
    pgid = pid
    try:
        os.killpg(pgid, signal.SIGTERM)
    except OSError:
        return
    deadline = time.monotonic() + graceful_timeout
    while time.monotonic() < deadline:
        try:
            os.killpg(pgid, 0)
        except OSError:
            return
        time.sleep(0.1)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except OSError:
        pass


def _write_manifest(
    processes: list[StackProcess],
    *,
    granian_services: tuple[GranianService, ...],
    taskiq_services: tuple[TaskiqWorkerService, ...],
) -> None:
    pytest_workers = resolve_pytest_workers()
    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "controller_pid": os.getpid(),
        "pytest_workers_requested": pytest_workers,
        "stack_scale_factor": stack_scale_factor(pytest_workers),
        "stack_capacity": _stack_capacity_snapshot(granian_services, taskiq_services),
        "processes": [vars(stack_process) for stack_process in processes],
    }
    STACK_MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _read_manifest_processes() -> list[StackProcess]:
    if not STACK_MANIFEST_PATH.exists():
        return []
    manifest = json.loads(STACK_MANIFEST_PATH.read_text(encoding="utf-8"))
    processes_raw = manifest.get("processes")
    if not isinstance(processes_raw, list):
        raise RuntimeError(f"Некорректный манифест стека: {STACK_MANIFEST_PATH}")
    return [StackProcess(**entry) for entry in processes_raw]


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _port_listening(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.5)
    try:
        return sock.connect_ex(("127.0.0.1", port)) == 0
    finally:
        sock.close()


MIN_LISTEN_BACKLOG = 1024


def _require_listen_backlog() -> None:
    """macOS режет listen-очередь до kern.ipc.somaxconn: granian (--backlog 1024) и проброс портов Docker
    теряют SYN под параллельным pytest, и тесты падают на connect к 127.0.0.1."""
    if sys.platform != "darwin":
        return
    raw = subprocess.run(
        ["sysctl", "-n", "kern.ipc.somaxconn"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    somaxconn = int(raw)
    if somaxconn < MIN_LISTEN_BACKLOG:
        raise SystemExit(
            f"test_stack: kern.ipc.somaxconn={somaxconn} < {MIN_LISTEN_BACKLOG}. "
            + "Выполните `sudo sysctl -w kern.ipc.somaxconn=4096` и перезапустите Docker Desktop "
            + "(его проброс портов читает лимит при старте), затем `make test-up`."
        )


def _seed_shared_stack_services(*args: str, timeout: float = 600) -> bool:
    """Шаг ``service_seed``: до спауна — сид общих данных, после — reconcile."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "scripts.testing.service_seed", *args],
            env=_build_process_env({}),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        print("test_stack: service_seed TIMEOUT", file=sys.stderr)
        return False
    if result.returncode != 0:
        print(f"test_stack: service_seed FAILED rc={result.returncode}", file=sys.stderr)
        return False
    return True


def cmd_up() -> int:
    _require_listen_backlog()
    _bootstrap_parent_test_env()
    cmd_down(quiet=True)

    # Reseed системной компании один раз до спауна: иначе каждый granian-воркер
    # crm делает полный reseed под pg_advisory_lock (~50s сериализовано на процесс).
    print("test_stack: reseed системной компании crm до спауна процессов...")
    if not _seed_shared_stack_services():
        return 1

    pytest_workers = resolve_pytest_workers()
    granian_services = build_granian_services(pytest_workers)
    taskiq_services = build_taskiq_worker_services(pytest_workers)
    # TEST_STACK_ONLY="crm,secrets,frontend": частичный стек на слабых машинах
    # (спавн всех ~100 процессов разом уходит в OOM). Манифест покрывает только
    # поднятое — `down` корректно гасит частичный стек.
    only = {
        name.strip()
        for name in os.environ.get("TEST_STACK_ONLY", "").split(",")
        if name.strip()
    }
    if only:
        granian_services = tuple(s for s in granian_services if s.name in only)
        taskiq_services = tuple(s for s in taskiq_services if s.name in only)
        print(
            f"test_stack: TEST_STACK_ONLY частичный стек "
            f"({len(granian_services)} granian + {len(taskiq_services)} taskiq): "
            f"{sorted(only)}"
        )
    started: list[tuple[str, subprocess.Popen[bytes]]] = []
    processes: list[StackProcess] = []
    cancel = threading.Event()

    def _terminate_started() -> None:
        cancel.set()
        for _, process in started:
            _terminate_process_group(process.pid)

    try:
        for granian_service in granian_services:
            process, stack_process = _spawn_granian(granian_service)
            started.append((granian_service.name, process))
            processes.append(stack_process)
        for taskiq_service in taskiq_services:
            process, stack_process = _spawn_taskiq(taskiq_service)
            started.append((taskiq_service.name, process))
            processes.append(stack_process)

        process_by_name = dict(started)
        print(
            f"test_stack: WORKERS={pytest_workers} scale={stack_scale_factor(pytest_workers):.2f}; "
            f"запущено {len(granian_services)} granian + "
            f"{len(taskiq_services)} taskiq процессов, ожидание readiness..."
        )

        errors: list[str] = []
        with ThreadPoolExecutor(
            max_workers=len(processes) + len(EXTERNAL_READINESS) + 1
        ) as pool:
            futures = []
            cache_future = pool.submit(_warm_sandbox_caches)
            for granian_service in granian_services:
                futures.append(
                    pool.submit(
                        _wait_granian_ready,
                        granian_service,
                        process_by_name[granian_service.name],
                        cancel,
                    )
                )
            for taskiq_service in taskiq_services:
                futures.append(
                    pool.submit(
                        _wait_taskiq_ready,
                        taskiq_service,
                        process_by_name[taskiq_service.name],
                        cancel,
                    )
                )
            for external in EXTERNAL_READINESS:
                if only and external.name not in only:
                    continue
                futures.append(pool.submit(_wait_external_ready, external, cancel))
            try:
                for future in futures:
                    failure = future.result()
                    if failure is not None:
                        errors.append(failure)
                errors.extend(cache_future.result())
            except BaseException:
                # Убить процессы до выхода из `with`: pool.shutdown(wait=True)
                # ждёт потоки — с cancel и мёртвыми детьми они выходят мгновенно.
                _terminate_started()
                raise

        if errors:
            print("test_stack: readiness FAILED, останавливаю стек:", file=sys.stderr)
            for error_text in errors:
                print(f"\n--- {error_text}", file=sys.stderr)
            _terminate_started()
            return 1

        # Сид каталога flows и reconcile stale-задач CRM — после readiness:
        # обе части ходят по HTTP в secrets/realtime/MCP-peers стека.
        print("test_stack: сид каталога flows + reconcile stale-задач после readiness...")
        if not _seed_shared_stack_services("after", timeout=600):
            _terminate_started()
            return 1

        probe_errors = [] if only else _run_sandbox_execute_probes()
        if probe_errors:
            print("test_stack: sandbox execute probes FAILED, останавливаю стек:", file=sys.stderr)
            for error_text in probe_errors:
                print(f"\n--- {error_text}", file=sys.stderr)
            _terminate_started()
            return 1
    except BaseException:
        # Обрыв до записи манифеста (Ctrl+C, сбой спавна): без terminate заспавненные
        # процессы остаются сиротами — cmd_down по манифесту их уже не найдёт.
        _terminate_started()
        raise

    _write_manifest(
        processes,
        granian_services=granian_services,
        taskiq_services=taskiq_services,
    )
    print(f"test_stack: стек готов, манифест {STACK_MANIFEST_PATH}")
    return 0


def cmd_down(*, quiet: bool = False) -> int:
    processes = _read_manifest_processes()
    if not processes:
        if not quiet:
            print("test_stack: манифест отсутствует, останавливать нечего")
        STACK_MANIFEST_PATH.unlink(missing_ok=True)
        return 0
    for stack_process in processes:
        if _pid_alive(stack_process.pid):
            _terminate_process_group(stack_process.pid)
            if not quiet:
                print(f"test_stack: {stack_process.name} (pid={stack_process.pid}) остановлен")
    STACK_MANIFEST_PATH.unlink(missing_ok=True)
    if not quiet:
        print("test_stack: стек остановлен")
    return 0


def cmd_status() -> int:
    processes = _read_manifest_processes()
    if not processes:
        print("test_stack: стек не запущен (нет манифеста)")
        return 1
    all_ok = True
    client = _redis_client(_TASKIQ_REDIS_URL)
    try:
        for stack_process in processes:
            alive = _pid_alive(stack_process.pid)
            if stack_process.kind == "granian" and stack_process.port is not None:
                ready = alive and _http_ready(
                    f"http://127.0.0.1:{stack_process.port}/health"
                )
                detail = f"port={stack_process.port}"
            elif stack_process.kind == "taskiq" and stack_process.stream_name is not None:
                ready = alive and _taskiq_stream_ready(client, stack_process.stream_name)
                detail = f"stream={stack_process.stream_name}"
            else:
                ready = alive
                detail = ""
            status_text = "OK" if ready else "FAIL"
            all_ok = all_ok and ready
            print(
                f"  [{status_text}] {stack_process.name} "
                f"(kind={stack_process.kind}, pid={stack_process.pid}, {detail})"
            )
    finally:
        client.close()
    return 0 if all_ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Супервизор тестового стека платформы")
    parser.add_argument("command", choices=("up", "down", "status"))
    args = parser.parse_args()
    if args.command == "up":
        return cmd_up()
    if args.command == "down":
        return cmd_down()
    return cmd_status()


if __name__ == "__main__":
    raise SystemExit(main())
