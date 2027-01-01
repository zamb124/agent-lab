"""
Супервизор тестового стека сервисов платформы — единственный владелец процессов.

`make test-up` вызывает `scripts.testing.stack up --infra`: параллельно стартует все granian
HTTP-сервисы и TaskIQ-воркеры, параллельно ждёт их readiness и пишет манифест
`/tmp/platform_test_stack.json`. По запросу фикстуры стек добавляет один TaskIQ
scheduler под межпроцессной блокировкой. Остановка всех процессов общая.

Команды:
    uv run python -m scripts.testing.stack up
    uv run python -m scripts.testing.stack down
    uv run python -m scripts.testing.stack status

Логи процессов: /tmp/platform_test_stack/<name>.log / <name>.err
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Generator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, as_completed, wait
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypedDict, get_args
from urllib.parse import urlparse

import httpx2
import psutil
import redis
import redis.exceptions as redis_exceptions
from pydantic import BaseModel
from redis.backoff import NoBackoff
from redis.retry import Retry

from apps.worker_manifest import WORKERS
from core.capabilities import (
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityManifest,
    CodeValidationRequest,
    CodeValidationResponse,
    execution_token_exp,
    issue_execution_token,
    locked_down_code_sandbox_policy,
)
from core.python_runtime import require_free_threading
from core.test_scope import TEST_SCOPE_DEFAULT_ENV, TEST_SCOPE_STATIC_E2E
from core.types import (
    JsonObject,
    JsonValue,
    parse_json_object,
    parse_json_value,
    require_json_object,
)
from core.utils.process_env import single_thread_math_env
from core.utils.time import utcnow_iso
from mobile.scripts.firebase_profile import stack_fcm_env
from scripts.testing.docker_engine import require_docker
from scripts.testing.google_workspace import PORT as GOOGLE_WORKSPACE_PORT
from scripts.testing.google_workspace import emulator_routes
from scripts.testing.process_preflight_cleanup import TEST_HTTP_HOST, ProcessCatalog, cleanup
from scripts.testing.processes import is_live
from scripts.testing.resources import FlowSeedStage, stack_stage
from scripts.testing.stack_lock import acquire_stack
from tests.fixtures.crawl_indexes import crawl_taxonomy_files
from tests.fixtures.test_database_env import (
    TEST_DATABASE_ENV,
    TEST_FLOWS_PORT,
    TEST_NETWORKLE_PORT,
    TEST_RAG_PORT,
    TEST_ROUTER_CONTROL_TOKEN,
    TEST_ROUTER_INFERENCE_TOKEN,
    TEST_ROUTER_SIGNING_ENV,
    TEST_SANDBOX_PORT,
    TEST_WARMUP_PRIVATE,
    clear_external_llm_env,
    configure_test_process,
    ensure_local_no_proxy,
    load_openfga_test_env_overlay,
    pop_livekit_proxies,
    router_identity_env,
)

# Пробы readiness этого процесса (запросы к 127.0.0.1) не должны идти через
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

_TASKIQ_REDIS_URL = TEST_DATABASE_ENV["TASKS__BROKER_URL"]
_TASKIQ_CONSUMER_GROUP = "taskiq"

# Общие env переменные для всех сервисов стека (те же БД, что в conftest и миграциях).
COMMON_TEST_ENV: dict[str, str] = {
    **TEST_DATABASE_ENV,
    "TESTING": "true",
    **{f"GOOGLE_WORKSPACE__API_BASES__{key.upper()}": value
       for key, value in emulator_routes(f"http://127.0.0.1:{GOOGLE_WORKSPACE_PORT}").items()},
    "PYTHONUNBUFFERED": "1",
    # Статический scope для запросов без X-Test-Scope (браузер/Electron в E2E-фазах -n0).
    TEST_SCOPE_DEFAULT_ENV: TEST_SCOPE_STATIC_E2E,
    # В TESTING генерация картинок идёт через MockLLM — фича обязана быть включена
    # независимо от машинного conf.local.json разработчика (ENV выше его в каскаде).
    "IMAGE_GEN__ENABLED": "true",
    "IMAGE_GEN__MODEL": "free",
    # В браузере проверяем выбор способа и сумму до перехода в банк. У стенда нет доступа к эквайрингу.
    "PAYMENT_PROVIDERS__DEFAULT_PROVIDER": "tinkoff_main",
    "PAYMENT_PROVIDERS__PROVIDERS__TINKOFF_MAIN__ENABLED": "true",
    "PAYMENT_PROVIDERS__PROVIDERS__TINKOFF_MAIN__RECEIPT_ENABLED": "true",
    "PAYMENT_PROVIDERS__PROVIDERS__TINKOFF_MAIN__TERMINAL_KEY": "TEST_DEMO",
    "PAYMENT_PROVIDERS__PROVIDERS__TINKOFF_MAIN__PASSWORD": "test-only",
    "PAYMENT_PROVIDERS__PROVIDERS__TINKOFF_MAIN__API_URL": "https://bank.invalid/v2",
    "SERVER__DOCUMENT_SERVER_DEV_UPSTREAM_URL": TEST_DATABASE_ENV["OFFICE__DOCUMENT_SERVER_PUBLIC_URL"],
    "CALLS__LIVEKIT_PUBLIC_URL": "http://localhost:7890",
    # Реальный GreenMail MTA (docker-compose): IMAPS-cert — self-signed из образа,
    # PEM закоммичен в tests/certs/greenmail-test-ca.pem; hostname-check off,
    # потому что CN серта не содержит localhost (цепочка всё равно верифицируется).
    "MAIL__TLS__EXTRA_CA_FILE": str(
        Path(__file__).resolve().parents[2] / "tests/certs/greenmail-test-ca.pem"
    ),
    "MAIL__TLS__CHECK_HOSTNAME": "false",
    "PUSH__ENABLED": "true",
    "PUSH__VAPID_PUBLIC_KEY": "BP1OB4uP0WSgQqumAOefg1PdsN9S7qA1-UK26qjSPa11ylB1HgbcrVi6peEUkhkdfrADeTa_dwypXYiucfbu3JQ",
    "PUSH__VAPID_PRIVATE_KEY": "lwzkecdrLZYcyUVhYUQuAnXYk92xup132qCCk5BtUEs",
    "PUSH__VAPID_EMAIL": "test@linnex.io",
    # Геокодинг провайдера — эмулятор Nominatim стека (не внешний OSM):
    # неизвестный адрес → [] → address_unverifiable, "lat,lng" → точка.
    "GEOCODING__NOMINATIM_BASE_URL": "http://127.0.0.1:18098",
    # DownloadService ФИАС — эмулятор стека (не внешний fias.nalog.ru).
    "GAR_INFO_URL": "http://127.0.0.1:18101/WebServices/Public",
    # Чтение логов и трейсов из Flows изолировано от экспорта OTLP. Эти операции ждут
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
    app_path: str | None
    port: int
    readiness_timeout: float
    env: dict[str, str] = field(default_factory=dict, repr=False)
    readiness_path: str = "/health"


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


def bootstrap_test_environment() -> None:
    """Probe-токены подписываются в родительском процессе test_stack — env как у дочерних сервисов."""
    from core.config.base import BaseSettings, set_settings

    configure_test_process(coordinator=True)
    set_settings(BaseSettings())


def resolve_pytest_workers(*, ui: bool = False) -> int:
    """Budget once for the shared stack, browser, and xdist processes."""
    raw = os.environ.get("WORKERS", "").strip()
    if raw not in ("", "auto"):
        workers = int(raw)
        if workers < 1:
            raise ValueError("WORKERS должен быть положительным")
        return workers
    cpu = os.process_cpu_count() or os.cpu_count() or 4
    bounds = [8 if ui else BASELINE_PYTEST_WORKERS, cpu // (3 if ui else 2)]
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
    except (ValueError, OSError, AttributeError):
        pass
    else:
        if pages > 0 and page_size > 0:
            bounds.append(pages * page_size // (4 << 30))
    return max(2, min(bounds))


def stack_scale_factor(pytest_workers: int | None = None) -> float:
    workers = pytest_workers if pytest_workers is not None else resolve_pytest_workers()
    if workers < 1:
        raise ValueError("WORKERS должен быть положительным")
    return workers / BASELINE_PYTEST_WORKERS


def scale_stack_workers(baseline: int, pytest_workers: int | None = None) -> int:
    """Keep capacity for nested service calls without booting a ten-worker stack for a small slice."""
    return max(min(2, baseline), math.ceil(baseline * stack_scale_factor(pytest_workers)))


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


def _test_flows_worker_concurrency(pytest_workers: int | None = None) -> int:
    """Параллельные process_flow_task: OCC ledger per-session, не глобальный lock.

    Раньше при WORKERS>1 оставляли 1 consumer «против гонок projection hash».
    Это сериализовало все A2A (включая NETWORKLE note-analyze) в одну очередь: под
    -n10 SendMessage collect ждёт, пока единственный worker доест чужие графы,
    NETWORKLE-задача остаётся running без error до poll 90 с. Hash mismatch —
    per session_id; разные context_id не делят head. Baseline 8.
    """
    if stress_profile_enabled():
        return _positive_int_env("STRESS_FLOWS_WORKER_CONSUMERS", 32)
    return scale_stack_workers(8, pytest_workers)


def build_granian_services(pytest_workers: int | None = None) -> tuple[GranianService, ...]:
    concurrency = (
        _positive_int_env("STRESS_SANDBOX_WORKERS", 4)
        if stress_profile_enabled()
        else scale_stack_workers(6, pytest_workers)
    )
    sandbox_env: dict[str, str] = {
        "SANDBOX_EXEC__BUILD_CONCURRENCY": str(concurrency),
        # One-shot programs compete for the same physical slots as speculative VMs.
        "SANDBOX_EXEC__SPECULATIVE_WARMUP": "false",
        "SERVER__HOST": TEST_HTTP_HOST,
        "SERVER__PORT": str(TEST_SANDBOX_PORT),
    }
    fcm_env = stack_fcm_env()
    return (
    GranianService(
        name="secrets",
        app_path="apps.secrets.main:app",
        port=9022,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="flows",
        app_path="apps.flows.main:app",
        port=TEST_FLOWS_PORT,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        env={"LLM_PROXY_USE_MOCK_AUTO": "1"},
    ),
    GranianService(name="rag", app_path="apps.rag.main:app", port=TEST_RAG_PORT, readiness_timeout=STACK_READINESS_TIMEOUT_SEC),
    GranianService(
        name="networkle",
        app_path="apps.networkle.main:app",
        port=TEST_NETWORKLE_PORT,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    GranianService(
        name="frontend",
        app_path="apps.frontend.main:app",
        port=9004,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        env={
            **fcm_env,
            "ROUTER_CONTROL": json.dumps({
                "inference_project": "inference",
                "network": "test",
                "flow_pools": [{
                    "company_id": "system", "user_id": "system", "flow_id": "public_search",
                    "project_id": "inference", "egress": "direct",
                }],
                "public_flows": [{
                    "company_id": "system", "user_id": "system", "flow_id": "public_search",
                    "project_id": "inference", "payment": "free", "local_search_rerank": True,
                    "issuer": "frontend.public_search", "embed_id": f"public_search_{branch}", "branch_id": branch,
                } for branch in ("quick", "deep", "research")],
            }),
            "ROUTER_CONTROL__SERVICE_TOKEN": TEST_ROUTER_CONTROL_TOKEN,
            "HOSTNAME": "frontend-e2e-pod",
        },
    ),
    GranianService(name="sync", app_path="apps.sync.main:app", port=9005, readiness_timeout=STACK_READINESS_TIMEOUT_SEC),
    GranianService(name="office", app_path="apps.office.main:app", port=9008, readiness_timeout=STACK_READINESS_TIMEOUT_SEC),
    GranianService(name="browser", app_path="apps.browser.main:app", port=9009, readiness_timeout=STACK_READINESS_TIMEOUT_SEC),
    GranianService(
        name="search",
        app_path="apps.search.main:app",
        port=9010,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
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
        name="router",
        app_path=None,
        port=9030,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
        env={
            **router_identity_env(),
            "ROUTER_LISTEN": "127.0.0.1:9030",
            "ROUTER_CONTROL_URL": "http://127.0.0.1:9004/frontend/api/internal/router",
            "ROUTER_CONTROL_TOKEN": TEST_ROUTER_CONTROL_TOKEN,
            **TEST_ROUTER_SIGNING_ENV,
            "ROUTER_INFERENCE_URL": "http://127.0.0.1:9014",
            "ROUTER_INFERENCE_TOKEN": TEST_ROUTER_INFERENCE_TOKEN,
        },
    ),
    GranianService(
        name="inference",
        app_path="tests.inference.replica:app",
        port=9014,
        readiness_timeout=max(240.0, STACK_READINESS_TIMEOUT_SEC),
        env={
            **single_thread_math_env(),
            "ROUTER_INFERENCE_TOKEN": TEST_ROUTER_INFERENCE_TOKEN,
            "ROUTER_WARMUP_PRIVATE_KEY": TEST_WARMUP_PRIVATE,
            "ROUTER_PERMIT_PUBLIC_KEY": TEST_ROUTER_SIGNING_ENV["ROUTER_PERMIT_PUBLIC_KEY"],
            # Real artifacts are admitted and drained by the owning pytest fixture.
            "INFERENCE__INFRA__CHAT_MODELS": "[]",
            "INFERENCE__INFRA__VAD_MODELS": "[]",
            "INFERENCE__INFRA__ENABLED_WORKERS": "[]",
            "INFERENCE__INFRA__STT_MODELS": "[]",
            "INFERENCE__INFRA__TTS_MODELS": "[]",
            "INFERENCE__INFRA__BACKEND": "placeholder",
            "INFERENCE__INFRA__ACCELERATOR": "cpu",
            "INFERENCE__INFRA__EMBEDDING_ACCELERATOR": "cpu",
            "INFERENCE__INFRA__RERANK_ACCELERATOR": "cpu",
            "INFERENCE__INFRA__GATEWAY_PORT": "9014",
        },
    ),
    GranianService(name="voice", app_path="apps.voice.main:app", port=9015, readiness_timeout=STACK_READINESS_TIMEOUT_SEC),
    GranianService(
        name="sandbox",
        app_path=None,
        port=TEST_SANDBOX_PORT,
        readiness_timeout=max(STACK_READINESS_TIMEOUT_SEC, 300.0),
        env=sandbox_env,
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
        name="realtime",
        app_path="apps.realtime.main:app",
        port=9025,
        # Exercise the actual Redis redelivery loop within a device session. Keep four
        # retry intervals at least as long as a live push lease (60 s).
        env={**fcm_env, "EVENTS__AUTOCLAIM_IDLE_MS": "15000"},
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
        name="google_workspace",
        app_path="tests.fixtures.google_api_emulator.live:app",
        port=GOOGLE_WORKSPACE_PORT,
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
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
    # Each TaskIQ process already runs async handlers concurrently. Reserve
    # multiple processes for nested flows and NetWorkle even on small runs.
    small = not stress_profile_enabled() and stack_scale_factor(pytest_workers) <= 0.5
    support = 1 if small else scale_stack_workers(2, pytest_workers)
    concurrency = {
        "flows_worker": _test_flows_worker_concurrency(pytest_workers),
        "search": support,
        "sync": support,
        "networkle": scale_stack_workers(8, pytest_workers),
        "networkle_summary": support,
        "idle": 1 if small else 2,
    }
    environments = {
        "search": {
            "CRAWL__MIN_EXTRACT_CHARS": "50",
            "CRAWL__TAXONOMY_FILES": json.dumps(crawl_taxonomy_files()),
            "CRAWL__BOOTSTRAP_TRANCO_ON_EMPTY": "false",
        },
        "sync": {
            "SERVER__SYNC_SERVICE_URL": "http://127.0.0.1:9005",
            "CALLS__SPEECH_TO_CHAT__SEGMENT_SECONDS": "2",
            "CALLS__SPEECH_TO_CHAT__POLL_INITIAL_DELAY_SECONDS": "0.5",
            "CALLS__SPEECH_TO_CHAT__POLL_INTERVAL_SECONDS": "1",
        },
        "shop": {
            "STOREFRONT_DOMAIN_SUFFIX": "lvh.me",
            "AGGREGATOR_HOST": "shop.lvh.me",
        },
        "geo": {"OSM_EXTRACT_URLS": json.dumps([f"file://{_MICRO_OSM_FIXTURE}"])},
    }
    if not stress_profile_enabled():
        # A Redis batch is reserved before TaskIQ applies its per-task
        # semaphore. Avoid a private backlog behind a busy consumer.
        environments["flows_worker"] = {"TASKS__STREAM_READ_COUNT": "1"}
    unknown = (concurrency.keys() | environments.keys()) - WORKERS.keys()
    if unknown:
        raise ValueError(f"Unknown TaskIQ queues in test configuration: {sorted(unknown)}")
    return tuple(
        TaskiqWorkerService(
            name=worker.service,
            worker_module=worker.target,
            stream_name=queue,
            workers=concurrency.get(queue, 1),
            readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
            env=environments.get(queue, {}),
        )
        for queue, worker in WORKERS.items()
    )


def _stack_capacity_snapshot(
    granian_services: tuple[GranianService, ...],
    taskiq_services: tuple[TaskiqWorkerService, ...],
) -> dict[str, int]:
    capacity = {service.name: 1 for service in granian_services}
    for service in taskiq_services:
        capacity[service.name] = service.workers
    return capacity


CENTRIFUGO_ORIGIN = TEST_DATABASE_ENV["REALTIME__CENTRIFUGO_API_URL"].removesuffix("/api")
EXTERNAL_READINESS: tuple[ExternalReadiness, ...] = (
    ExternalReadiness(
        name="centrifugo", url=f"{CENTRIFUGO_ORIGIN}/health", readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
    ExternalReadiness(
        name="browser",
        url=f"{TEST_DATABASE_ENV['BROWSER__CDP_URL']}/json/version",
        readiness_timeout=STACK_READINESS_TIMEOUT_SEC,
    ),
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


def build_process_env(service_env: dict[str, str], *, service: str = "") -> dict[str, str]:
    from scripts.dev.router_env import scope

    if service == "router":
        return scope(service, service_env)
    process_env = os.environ.copy()
    clear_external_llm_env(process_env)
    if service == "sync":
        # The employee joins from the Sync API process, independently of pytest.
        _ = pop_livekit_proxies(process_env)
    process_env.update(COMMON_TEST_ENV)
    process_env.update(load_openfga_test_env_overlay())
    process_env.update(service_env)
    if service in {"browser", WORKERS["search"].service}:
        key = "PROXY__ENABLED"
        if key not in service_env and key not in os.environ:
            _ = process_env.pop(key, None)
        elif key not in service_env:
            process_env[key] = os.environ[key]
    if process_env.pop("TEST_ROUTER_CONSOLE", "1") == "1" and service == "frontend":
        from scripts.testing.router_console import PROVIDER_ENDPOINT, console_routes

        # Control and the catalog share the same two loopback targets even in a mixed test run.
        targets = console_routes(os.getpid())
        for target in targets:
            if target.endpoint != PROVIDER_ENDPOINT:
                raise ValueError("Console fixture requires the local provider")
            process_env[f"PROXY__ROUTER__PROVIDERS__{target.provider.upper()}"] = target.egress
        process_env["ROUTER_CONTROL__ROUTES"] = json.dumps([
            target.model_dump(mode="json", exclude_none=True) for target in targets
        ])
        process_env["LLM__OPENAI__BASE_URL"] = PROVIDER_ENDPOINT
        process_env["LLM__OPENAI__API_KEY"] = "provider-key"
        process_env["LLM__OPENAI__API_KEYS"] = "[]"
        process_env["LLM__OPENAI__MODELS_URL"] = PROVIDER_ENDPOINT + "/models"
    _ = process_env.pop("PYTEST_XDIST_WORKER", None)
    _ = process_env.pop("PYTEST_XDIST_WORKER_COUNT", None)
    return scope(service, process_env)


def _http_command(service: GranianService, sandbox: Path | None) -> list[str]:
    if service.name == "router":
        from scripts.dev.run import ROUTER_EXECUTABLE
        return [str(ROUTER_EXECUTABLE)]
    if service.app_path is None:
        if service.name != "sandbox" or sandbox is None:
            raise ValueError(f"Missing executable for {service.name}")
        return [str(sandbox), "serve"]
    return [
        sys.executable,
        "-m",
        "granian",
        "--interface",
        "asgi",
        service.app_path,
        "--host",
        TEST_HTTP_HOST,
        "--port",
        str(service.port),
        "--http",
        "auto",
        "--ws",
        # Free-threaded Granian shares the app across worker threads. OpenFGA,
        # Redis and DB pools belong to a single ASGI event loop per process.
        "--workers",
        "1",
        "--runtime-threads",
        "2",
        "--log-level",
        "error",
        "--no-access-log",
    ]


def _taskiq_command(service: TaskiqWorkerService) -> list[str]:
    # Keep waiting sessions in the broker. Default TaskIQ capacity (100 per
    # process) lets a single cohort retain all its graphs and exhaust VM
    # deadlines before execution starts. Leave room for nested flow calls.
    limits = ()
    if service.stream_name == "flows_worker" and not stress_profile_enabled():
        limits = ("--max-async-tasks", "4")
    return [
        sys.executable,
        "-m",
        "taskiq",
        "worker",
        service.worker_module,
        "--max-fails",
        "1",
        "-w",
        str(service.workers),
        *limits,
    ]


def _log_paths(name: str) -> tuple[Path, Path]:
    STACK_LOG_DIR.mkdir(parents=True, exist_ok=True)
    return STACK_LOG_DIR / f"{name}.log", STACK_LOG_DIR / f"{name}.err"


def _tail_file(path: Path, lines: int = 40) -> str:
    if not path.exists():
        return "(нет файла)"
    content = path.read_text(encoding="utf-8", errors="replace")
    return "\n".join(content.splitlines()[-lines:]) or "(пусто)"


def http_ready(url: str) -> bool:
    try:
        with httpx2.stream("GET", url, timeout=1.0, trust_env=False, follow_redirects=True) as response:
            return response.is_success
    except (httpx2.HTTPError, TimeoutError, OSError):
        return False


def _http_json(url: str, *, timeout_seconds: float) -> JsonValue:
    response = httpx2.get(url, timeout=timeout_seconds, trust_env=False, follow_redirects=True)
    return parse_json_value(response.raise_for_status().content, field_name="response")


def _http_post_json(url: str, payload: JsonObject, *, timeout_seconds: float) -> JsonValue:
    response = httpx2.post(
        url, json=payload, timeout=timeout_seconds, trust_env=False,
        headers={"X-Request-Id": "test-stack-probe", "X-Trace-Id": "test-stack-probe-trace"},
    )
    return parse_json_value(response.raise_for_status().content, field_name="response")


def _probe_sandbox_capabilities_manifest() -> str | None:
    url = f"http://127.0.0.1:{TEST_SANDBOX_PORT}/sandbox/api/v1/capabilities/manifest"
    try:
        payload = require_json_object(
            _http_json(url, timeout_seconds=10.0),
            field_name="sandbox_capabilities_manifest",
        )
        if "version" not in payload:
            return f"sandbox capabilities manifest probe: unexpected payload {payload!r}"
    except (httpx2.HTTPError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return f"sandbox capabilities manifest probe failed: {exc}"
    return None


def _probe_sandbox_python_execute() -> str | None:
    claims = CapabilityExecutionTokenClaims(
        company_id="system",
        user_id="system",
        flow_id="test_stack_probe_flow",
        branch_id="main",
        session_id="test_stack_probe_flow:test_stack_probe_context",
        task_id="test_stack_probe_task",
        context_id="test_stack_probe_context",
        channel="a2a",
        request_id="test-stack-sandbox-probe",
        exp=execution_token_exp(300),
    )
    wall_time_limit_seconds = 90
    request = CodeValidationRequest(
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
            trace_id="test-stack-sandbox-probe-trace",
        ),
        capability_manifest=CapabilityManifest(version="test-stack-probe", capabilities=[]),
    )
    url = f"http://127.0.0.1:{TEST_SANDBOX_PORT}/sandbox/api/v1"
    try:
        publication = CodeValidationResponse.model_validate(
            _http_post_json(f"{url}/validate", request.model_dump(mode="json"), timeout_seconds=90.0)
        )
        if not publication.valid:
            return f"sandbox python publication failed: {publication.error}"
        execution = publication.invocation(
            args={}, state={}, context=request.context, timeout_seconds=wall_time_limit_seconds,
        )
        payload = require_json_object(
            _http_post_json(f"{url}/exec", execution.model_dump(mode="json"), timeout_seconds=wall_time_limit_seconds + 5),
            field_name="sandbox_execute_response",
        )
        if payload.get("status") != "completed":
            return f"sandbox python execute probe failed: {payload!r}"
    except (httpx2.HTTPError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return f"sandbox python execute probe failed: {exc}"
    return None


def _prepare_editor_packages() -> str | None:
    """Установить пакеты редактора один раз до запуска параллельных тестов."""
    from scripts.dev.editor_packages import ensure_editor_packages

    try:
        ensure_editor_packages()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"editor packages: {exc}"
    return None


def taskiq_redis() -> redis.Redis:
    redis_url = _TASKIQ_REDIS_URL
    parsed = urlparse(redis_url)
    if parsed.hostname is None or parsed.port is None:
        raise ValueError(f"Некорректный Redis URL: {redis_url}")
    db_part = parsed.path.lstrip("/")
    return redis.Redis(
        host=parsed.hostname,
        port=parsed.port,
        db=int(db_part) if db_part else 0,
        decode_responses=True, socket_connect_timeout=1, socket_timeout=1,
    )


class TaskiqGroup(BaseModel):
    consumers: int
    pending: int
    lag: int | None

    @property
    def idle(self) -> bool:
        return self.consumers > 0 and self.pending == 0 and self.lag == 0


def taskiq_group(client: redis.Redis, stream_name: str) -> TaskiqGroup | None:
    try:
        groups = client.xinfo_groups(stream_name)
    except redis_exceptions.ResponseError as exc:
        if "no such key" in str(exc).lower():
            return None
        raise
    for group in groups:
        if group.get("name") == _TASKIQ_CONSUMER_GROUP:
            return TaskiqGroup.model_validate(group, strict=True)
    return None


def taskiq_stream_ready(client: redis.Redis, stream_name: str, *, workers: int = 1) -> bool:
    """Перед стартом тестов каждый процесс должен подключиться к группе taskiq."""
    group = taskiq_group(client, stream_name)
    return group is not None and group.consumers >= workers


class PendingDelivery(TypedDict):
    consumer: str
    id: str
    idle_ms: int
    deliveries: int


@dataclass
class TaskiqTrace:
    """The sampler owns the counters until record_taskiq has joined its thread."""

    phase: str = "functional"
    # Publish one snapshot to the console thread so queue depth and age agree.
    flows: tuple[TaskiqGroup | None, int] = (None, 0)
    exited: dict[int, str] = field(default_factory=dict)
    functional_loss: bool = False
    peaks: dict[str, dict[str, dict[str, int]]] = field(default_factory=dict)

    def observe(
        self, phase: str, stream: str, group: TaskiqGroup | None, pending: list[PendingDelivery] | None = None,
    ) -> None:
        idle_ms = max((item["idle_ms"] for item in pending or ()), default=0)
        if stream == "flows_worker":
            self.flows = group, idle_ms
        counters = self.peaks.setdefault(phase, {}).setdefault(
            stream, {"samples": 0, "unknown": 0, "max_lag": 0, "max_pending": 0, "backlogged_samples": 0},
        )
        counters["samples"] += 1
        if pending:
            counters["max_sampled_idle_ms"] = max(counters.get("max_sampled_idle_ms", 0), idle_ms)
            for item in pending:
                counters["max_sampled_deliveries"] = max(counters.get("max_sampled_deliveries", 0), item["deliveries"])
        if group is not None:
            counters["max_pending"] = max(counters["max_pending"], group.pending)
        if group is None or group.lag is None:
            counters["unknown"] += 1
        else:
            counters["max_lag"] = max(counters["max_lag"], group.lag)
            counters["backlogged_samples"] += int(group.lag > 0)


def taskiq_pending_sample(client: redis.Redis, stream: str, group: TaskiqGroup) -> list[PendingDelivery]:
    """A drained input queue can still have stalled consumers. Never read or claim payloads."""
    if not group.pending:
        return []
    entries = client.xpending_range(stream, _TASKIQ_CONSUMER_GROUP, "-", "+", min(group.pending, 32))
    return [
        PendingDelivery(
            consumer=str(entry["consumer"]), id=str(entry["message_id"]),
            idle_ms=int(entry["time_since_delivered"]), deliveries=int(entry["times_delivered"]),
        )
        for entry in entries
    ]


@contextmanager
def record_taskiq(path: Path, processes: list[StackProcess], trace: TaskiqTrace) -> Generator[None]:
    """Sample queue health and cancel the dependent task on permanent process loss."""
    loop = asyncio.get_running_loop()
    dependent = asyncio.current_task()
    assert dependent is not None
    stop = threading.Event()
    streams = tuple(dict.fromkeys(p.stream_name for p in processes if p.stream_name))

    def record_exits(phase: str) -> None:
        for process in processes:
            if process.pid not in trace.exited and not process.alive():
                detail = f"{process.name} pid={process.pid} phase={phase}"
                trace.exited[process.pid] = detail
                if phase == "functional":
                    trace.functional_loss = True
                print(f"Stack process exited: {detail}", file=sys.stderr, flush=True)
                if len(trace.exited) == 1 and not stop.is_set():
                    _ = loop.call_soon_threadsafe(dependent.cancel, "stack-health")

    def sample() -> None:
        with taskiq_redis() as client, path.open("w", buffering=1) as log:
            # The next sample is our retry. Built-in backoff can otherwise block
            # process checks and the supervisor's join for 15s on each outage.
            client.set_retry(Retry(NoBackoff(), 0))
            while True:
                phase = trace.phase
                row: dict[str, object] = {"time": time.time(), "phase": phase}
                record_exits(phase)
                if trace.exited:
                    row["exited"] = list(trace.exited.values())
                    print(json.dumps(row), file=log)
                    return
                for stream in streams:
                    group = None
                    if "error" not in row:
                        try:
                            group = taskiq_group(client, stream)
                        except redis_exceptions.RedisError as exc:
                            row["error"] = type(exc).__name__
                    pending = None
                    row[stream] = group.model_dump() if group else None
                    if group is not None:
                        try:
                            pending = taskiq_pending_sample(client, stream, group)
                        except redis_exceptions.RedisError as exc:
                            row[f"{stream}_sample_error"] = type(exc).__name__
                            row["error"] = type(exc).__name__
                        else:
                            if pending:
                                row[f"{stream}_pending"] = pending
                    trace.observe(phase, stream, group, pending)
                print(json.dumps(row), file=log)
                if stop.wait(1):
                    return

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="taskiq-metrics") as pool:
        task = pool.submit(sample)
        try:
            yield
        finally:
            stop.set()
            task.result()
            record_exits(trace.phase)


async def wait_for_taskiq_idle(stream: str, *, timeout: float = STACK_READINESS_TIMEOUT_SEC) -> None:
    """Poll until all submitted work finishes. Cancellation must stop the poll loop."""
    deadline = time.monotonic() + timeout
    with taskiq_redis() as client:
        while True:
            group = await asyncio.to_thread(taskiq_group, client, stream)
            if group and group.idle:
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"TaskIQ {stream} still busy after {timeout:g}s ({group})")
            await asyncio.sleep(min(0.5, remaining))


@dataclass
class StackProcess:
    name: str
    kind: str
    pid: int
    port: int | None
    stream_name: str | None
    log_file: str
    err_file: str

    def alive(self) -> bool:
        return _scheduler_alive(self.pid) if self.kind == "scheduler" else is_live(self.pid)

    def origin(self) -> str:
        if self.kind != "granian" or self.port is None:
            raise ValueError(f"{self.name} is not an HTTP service")
        return f"http://127.0.0.1:{self.port}"


def _spawn(
    name: str, kind: str, command: list[str], env: dict[str, str], *,
    port: int | None = None, stream_name: str | None = None,
) -> tuple[subprocess.Popen[bytes], StackProcess]:
    log_path, err_path = _log_paths(name)
    with log_path.open("wb") as stdout, err_path.open("wb") as stderr:
        process = subprocess.Popen(
            command, stdout=stdout, stderr=stderr, env=build_process_env(env, service=name), start_new_session=True,
        )
    return process, StackProcess(name, kind, process.pid, port, stream_name, str(log_path), str(err_path))


type Probes = dict[Future[str | None], str]

# Indexing the system company sends embeddings via Router and its control plane.
_NETWORKLE_SEED_SERVICES = frozenset({"frontend", "router", "inference"})


def first_readiness_failure(
    probes: Probes, *, start_seeds: Callable[[], Probes] | None = None,
    start_networkle: Callable[[], Future[str | None]] | None = None,
    start_guest: Callable[[], Future[str | None]] | None = None,
) -> str | None:
    """Surface failures immediately and name dependencies still on the critical path."""
    started = time.monotonic()
    # The catalog requires system membership from Networkle, but no VM or editor packages.
    # Keep monitoring their probes. A failed probe still invalidates the whole stack.
    independent = {"http/sandbox", "sandbox-guest", "editor"}
    pending = set(probes)
    dependencies = {f"http/{service}" for service in _NETWORKLE_SEED_SERVICES}
    while True:
        waiting = {probes[probe] for probe in pending}
        if start_networkle is not None and waiting.isdisjoint(dependencies):
            networkle = start_networkle()
            start_networkle = None
            probes[networkle] = "seed-networkle"
            pending.add(networkle)
            waiting.add("seed-networkle")
        # Publication needs the seeded system member even when Sandbox HTTP
        # was first to respond. Never retry a permission error to mask this race.
        if start_guest is not None and start_networkle is None and waiting.isdisjoint({"http/sandbox", "seed-networkle"}):
            guest = start_guest()
            start_guest = None
            probes[guest] = "sandbox-guest"
            pending.add(guest)
        if start_seeds is not None and waiting <= independent:
            seeds = start_seeds()
            start_seeds = None
            probes.update(seeds)
            pending.update(seeds)
        if not pending:
            return None
        done, pending = wait(pending, timeout=10, return_when=FIRST_COMPLETED)
        elapsed = time.monotonic() - started
        if not done:
            names = ", ".join(sorted(probes[probe] for probe in pending))
            print(f"readiness {elapsed:.1f}s waiting for {names}", flush=True)
        for probe in done:
            failure = probe.result()
            if failure is not None:
                return failure
            print(f"readiness {elapsed:.1f}s ready {probes[probe]}", flush=True)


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
        if http_ready(url):
            return _probe_sandbox_capabilities_manifest() if service.name == "sandbox" else None
        _ = cancel.wait(0.25)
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
    client = taskiq_redis()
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
            try:
                if taskiq_stream_ready(client, service.stream_name, workers=service.workers):
                    return None
            except (redis_exceptions.TimeoutError, redis_exceptions.ConnectionError):
                # A transient Redis probe failure during cold startup is not
                # readiness. Keep the same deadline and check the worker on every pass.
                if cancel.wait(1.0):
                    break
                continue
            _ = cancel.wait(0.25)
        if cancel.is_set():
            return f"{service.name}: readiness прерван"
        log_path, err_path = _log_paths(service.name)
        return (
            f"{service.name}: не дождались {service.workers} потребителей taskiq в стриме {service.stream_name!r} "
            f"за {service.readiness_timeout}s.\n"
            f"stderr tail:\n{_tail_file(err_path)}\n"
            f"stdout tail:\n{_tail_file(log_path)}"
        )
    finally:
        client.close()


def _wait_external_ready(external: ExternalReadiness, cancel: threading.Event) -> str | None:
    deadline = time.monotonic() + external.readiness_timeout
    while time.monotonic() < deadline and not cancel.is_set():
        if http_ready(external.url):
            return None
        _ = cancel.wait(0.5)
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


def _stop_groups(pids: list[int]) -> None:
    if pids:
        with ThreadPoolExecutor(max_workers=len(pids)) as pool:
            _ = list(pool.map(_terminate_process_group, pids))


def _write_manifest(
    processes: list[StackProcess],
    *,
    granian_services: tuple[GranianService, ...],
    taskiq_services: tuple[TaskiqWorkerService, ...],
    external_services: tuple[ExternalReadiness, ...],
) -> None:
    pytest_workers = resolve_pytest_workers()
    manifest = {
        "created_at": utcnow_iso(),
        "controller_pid": os.getpid(),
        "external": {probe.name: probe.url for probe in external_services},
        "pytest_workers_requested": pytest_workers,
        "stack_scale_factor": stack_scale_factor(pytest_workers),
        "stack_capacity": _stack_capacity_snapshot(granian_services, taskiq_services),
        "processes": [vars(stack_process) for stack_process in processes],
    }
    _publish_manifest(manifest)


def _publish_manifest(manifest: object) -> None:
    pending = STACK_MANIFEST_PATH.with_suffix(".tmp")
    _ = pending.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    _ = pending.replace(STACK_MANIFEST_PATH)


class StackManifest(BaseModel):
    controller_pid: int
    processes: list[StackProcess]
    external: dict[str, str]

    @classmethod
    def load(cls) -> "StackManifest":
        try:
            return cls.model_validate_json(STACK_MANIFEST_PATH.read_bytes(), strict=True)
        except FileNotFoundError as exc:
            raise RuntimeError("Test stack is missing. Run make test-up") from exc

    def require(self, name: str) -> StackProcess:
        """A stale endpoint or Redis consumer cannot substitute for the live process."""
        matches = [row for row in self.processes if row.name == name]
        if len(matches) != 1 or not matches[0].alive():
            raise RuntimeError(f"Expected one running {name} in the test stack. Run make test-up")
        return matches[0]


def _read_manifest_processes() -> list[StackProcess]:
    return StackManifest.load().processes if STACK_MANIFEST_PATH.exists() else []


_SCHEDULER_TARGET = "apps.scheduler.scheduler:scheduler"


def _scheduler_alive(pid: int) -> bool:
    try:
        return _SCHEDULER_TARGET in psutil.Process(pid).cmdline()
    except psutil.Error:
        return False


def ensure_taskiq_scheduler() -> int:
    """Activate once, on first demand across xdist workers. Stack down owns teardown."""
    # The lock inode must survive replacement of the manifest.
    with STACK_MANIFEST_PATH.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        registered = _read_manifest_processes()
        if not registered:
            raise RuntimeError("TaskIQ scheduler requires make test-up")
        manifest = parse_json_object(STACK_MANIFEST_PATH.read_bytes())
        if manifest.get("scheduler_starting"):
            raise RuntimeError("TaskIQ scheduler failed to start, see taskiq_scheduler.err and rebuild the stack")
        schedulers = [entry for entry in registered if entry.kind == "scheduler"]
        if schedulers:
            if len(schedulers) != 1 or not schedulers[0].alive():
                raise RuntimeError("Invalid TaskIQ scheduler registration, rebuild the test stack")
            return schedulers[0].pid

        rows = manifest["processes"]
        if not isinstance(rows, list):
            raise ValueError("Invalid stack manifest")
        process, entry = _spawn(
            "taskiq_scheduler", "scheduler",
            [sys.executable, "-m", "taskiq", "scheduler", _SCHEDULER_TARGET],
            {"LOGGING__LEVEL": "INFO"},
        )
        try:
            # Persist ownership before readiness. A lost worker cannot leave an
            # unregistered scheduler or cause the next worker to launch another.
            rows.append(require_json_object(vars(entry)))
            manifest["scheduler_starting"] = True
            _publish_manifest(manifest)
            deadline = time.monotonic() + STACK_READINESS_TIMEOUT_SEC
            with Path(entry.log_file).open(encoding="utf-8", errors="replace") as log:
                while process.poll() is None and time.monotonic() < deadline:
                    if "task.scheduler_ready" in log.read():
                        del manifest["scheduler_starting"]
                        _publish_manifest(manifest)
                        return entry.pid
                    time.sleep(0.1)
            raise RuntimeError(
                f"TaskIQ scheduler startup failed: {_tail_file(Path(entry.err_file))}\n"
                + f"{_tail_file(Path(entry.log_file))}"
            )
        except BaseException:
            _terminate_process_group(entry.pid)
            _ = rows.pop()
            _publish_manifest(manifest)
            raise


MIN_LISTEN_BACKLOG = 1024


def listen_backlog() -> int | None:
    if sys.platform != "darwin":
        return None
    raw = subprocess.run(
        ["sysctl", "-n", "kern.ipc.somaxconn"],
        capture_output=True, text=True, check=True, timeout=5,
    ).stdout.strip()
    return int(raw)


def needs_serial_stack(somaxconn: int | None) -> bool:
    # Darwin resets the backlog on reboot. An automatic run can still use
    # the supported single-worker profile. Never downgrade an explicit load.
    return (
        somaxconn is not None and somaxconn < MIN_LISTEN_BACKLOG
        and not stress_profile_enabled()
        and all(os.environ.get(key, "").strip() in ("", "auto") for key in ("WORKERS", "XDIST_WORKERS"))
    )


def _require_listen_backlog() -> None:
    """Granian and Docker's port forwarding drop connections when the listen queue fills."""
    if resolve_pytest_workers() == 1 and os.environ.get("XDIST_WORKERS", "").strip() in ("", "auto", "1"):
        return
    somaxconn = listen_backlog()
    if needs_serial_stack(somaxconn):
        print(f"test_stack: kern.ipc.somaxconn={somaxconn}, выбран WORKERS=1", flush=True)
        os.environ["WORKERS"] = "1"
        return
    if somaxconn is not None and somaxconn < MIN_LISTEN_BACKLOG:
        raise SystemExit(
            f"test_stack: kern.ipc.somaxconn={somaxconn} < {MIN_LISTEN_BACKLOG}. "
            + "Для последовательных тестов запустите `make test-up WORKERS=1` и pytest с -n1. "
            + "Для параллельных выполните `sudo sysctl -w kern.ipc.somaxconn=4096` и перезапустите Docker Desktop "
            + "(его проброс портов читает лимит при старте), затем `make test-up`."
        )


def _seed(phase: str, cancel: threading.Event | None = None) -> str | None:
    with stack_stage(f"seed-{phase}"):
        with subprocess.Popen(
            [sys.executable, "-m", "scripts.testing.service_seed", phase],
            env=build_process_env({}),
        ) as child:
            deadline = time.monotonic() + 600
            try:
                while child.poll() is None:
                    if cancel is not None and cancel.is_set():
                        raise RuntimeError(f"seed-{phase} cancelled")
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(child.args, 600)
                    try:
                        _ = child.wait(timeout=0.25)
                    except subprocess.TimeoutExpired:
                        continue
                if child.returncode:
                    raise subprocess.CalledProcessError(child.returncode, child.args)
            finally:
                if child.poll() is None:
                    child.kill()
    return None


def parallel_setup[T](primary: Callable[[], T], *peers: Callable[[], None]) -> T:
    """Run independent setup in parallel and join it before using the artifact."""
    with ThreadPoolExecutor(max_workers=len(peers)) as pool:
        tasks = [pool.submit(step) for step in peers]
        result = primary()
        for task in as_completed(tasks):
            task.result()
        return result


def _selected_services(selection: str) -> set[str]:
    return {name.strip() for name in selection.split(",") if name.strip()}


def required_stack_stages(selection: str) -> frozenset[str]:
    stages = {
        "infra", "ui-build", "router-build", "platform", "index-inference",
        "seed-networkle", "readiness", "seed-flows", "seed-reconcile",
    }
    stages.update(get_args(FlowSeedStage))
    only = _selected_services(selection)
    if not only or "sandbox" in only:
        stages.update(("sandbox-kit", "sandbox-build"))
    return frozenset(stages)


def _preflight() -> None:
    from scripts.testing.sandbox_kata import ensure_local_node, sync_test_clock

    _require_listen_backlog()
    if "sandbox-kit" in required_stack_stages(os.environ.get("TEST_STACK_ONLY", "")):
        with stack_stage("sandbox-kit"):
            ensure_local_node()
            sync_test_clock()


def _cleanup(*, dry_run: bool = False) -> int:
    services = build_granian_services()
    catalog = ProcessCatalog(
        ports={service.port for service in services},
        sandbox_port=TEST_SANDBOX_PORT,
        router_port=next((service.port for service in services if service.name == "router"), None),
        granian=tuple(service.app_path for service in services if service.app_path is not None),
        taskiq=(*(item.worker_module for item in build_taskiq_worker_services()), _SCHEDULER_TARGET),
    )
    return cleanup(catalog, dry_run=dry_run)


def _prepare_database(*, infra: bool = True) -> None:
    _ = cmd_down(quiet=True)
    if infra:
        with stack_stage("infra"):
            if _cleanup():
                raise RuntimeError("test_stack: cleanup failed")
            _ = subprocess.run(["make", "--no-print-directory", "_test-infra-up"], check=True)
    bootstrap_test_environment()


def _build_router() -> None:
    from scripts.dev.run import router_binary

    # Every stack needs Router to seed Networkle, including partial stacks.
    with stack_stage("router-build"):
        _ = router_binary()


def _build_ui() -> None:
    with stack_stage("ui-build"):
        _ = subprocess.run(["make", "--no-print-directory", "ui-build"], check=True)


def cmd_up(*, infra: bool) -> int:
    from scripts.dev.sandbox_cargo import sandbox_binary
    from scripts.testing.sandbox_kata import local_sandbox_env

    require_free_threading()
    if infra:
        # Standalone test-up and queued runs must check again under the
        # stack lease, before tearing down a previously usable stack.
        try:
            print(f"test_stack: Docker Engine {require_docker()}", flush=True)
        except RuntimeError as error:
            raise SystemExit(str(error)) from error
    _preflight()
    only = _selected_services(os.environ.get("TEST_STACK_ONLY", ""))

    def build_sandbox() -> Path | None:
        if only and "sandbox" not in only:
            return None
        with stack_stage("sandbox-build"):
            return sandbox_binary()

    if infra:
        sandbox = parallel_setup(build_sandbox, _prepare_database, _build_ui, _build_router)
    else:
        sandbox = parallel_setup(build_sandbox, lambda: _prepare_database(infra=False), _build_router)

    pytest_workers = resolve_pytest_workers()
    granian_services = build_granian_services(pytest_workers)
    taskiq_services = build_taskiq_worker_services(pytest_workers)
    external_services = tuple(
        probe for probe in EXTERNAL_READINESS
        if not only or probe.name in only or (probe.name == "centrifugo" and "realtime" in only)
    )
    # TEST_STACK_ONLY="networkle,secrets,frontend": частичный стек на слабых машинах
    # (спавн всех ~100 процессов разом уходит в OOM). Манифест покрывает только
    # поднятое — `down` корректно гасит частичный стек.
    if only:
        from apps.flows.src.services.mcp_defaults import PLATFORM_MCP_SERVICES

        # Every stack seeds the live Flows catalog before dispatch.
        only.update(PLATFORM_MCP_SERVICES, _NETWORKLE_SEED_SERVICES)
        granian_services = tuple(s for s in granian_services if s.name in only)
        taskiq_services = tuple(s for s in taskiq_services if s.name in only)
        print(
            "test_stack: TEST_STACK_ONLY частичный стек "
            + f"({len(granian_services)} granian + {len(taskiq_services)} taskiq): "
            + f"{sorted(only)}"
        )
    started: list[tuple[str, subprocess.Popen[bytes]]] = []
    processes: list[StackProcess] = []
    cancel = threading.Event()

    def _terminate_started() -> None:
        cancel.set()
        _stop_groups([process.pid for _, process in started])

    try:
        for granian_service in granian_services:
            service_env = granian_service.env
            if granian_service.name == "sandbox":
                service_env = {**local_sandbox_env(testing=True), **service_env}
            process, stack_process = _spawn(
                granian_service.name, "granian", _http_command(granian_service, sandbox),
                service_env, port=granian_service.port,
            )
            started.append((granian_service.name, process))
            processes.append(stack_process)
        for taskiq_service in taskiq_services:
            process, stack_process = _spawn(
                taskiq_service.name, "taskiq", _taskiq_command(taskiq_service),
                taskiq_service.env, stream_name=taskiq_service.stream_name,
            )
            started.append((taskiq_service.name, process))
            processes.append(stack_process)

        process_by_name = dict(started)
        print(
            f"test_stack: WORKERS={pytest_workers} scale={stack_scale_factor(pytest_workers):.2f}; "
            + f"запущено {len(granian_services)} granian + "
            + f"{len(taskiq_services)} taskiq процессов, ожидание readiness..."
        )

        with stack_stage("readiness"), ThreadPoolExecutor(
            max_workers=len(processes) + len(external_services) + 1
        ) as pool:
            futures = {pool.submit(_prepare_editor_packages): "editor"}
            for service in granian_services:
                probe = pool.submit(_wait_granian_ready, service, process_by_name[service.name], cancel)
                futures[probe] = f"http/{service.name}"
            for worker in taskiq_services:
                probe = pool.submit(_wait_taskiq_ready, worker, process_by_name[worker.name], cancel)
                futures[probe] = f"taskiq/{worker.name}"
            for external in external_services:
                probe = pool.submit(_wait_external_ready, external, cancel)
                futures[probe] = f"external/{external.name}"

            def start_seeds() -> Probes:
                return {
                    pool.submit(_seed, phase, cancel): f"seed-{phase}"
                    for phase in ("flows", "reconcile")
                }

            try:
                failure = first_readiness_failure(
                    futures, start_seeds=start_seeds, start_networkle=lambda: pool.submit(_seed, "networkle", cancel),
                    start_guest=(lambda: pool.submit(_probe_sandbox_python_execute)) if "sandbox" in process_by_name else None,
                )
                if failure is not None:
                    raise RuntimeError(f"test_stack: readiness FAILED: {failure}")
            finally:
                cancel.set()

            # The dispatch receipt must not become ready before workers can read the manifest.
            _write_manifest(
                processes,
                granian_services=granian_services,
                taskiq_services=taskiq_services,
                external_services=external_services,
            )
    except BaseException:
        # Обрыв до записи манифеста (Ctrl+C, сбой спавна): без terminate заспавненные
        # процессы остаются сиротами — cmd_down по манифесту их уже не найдёт.
        _terminate_started()
        raise

    print(f"test_stack: стек готов, манифест {STACK_MANIFEST_PATH}")
    return 0


def cmd_down(*, quiet: bool = False) -> int:
    from scripts.testing.sandbox_kata import prune_programs

    processes = _read_manifest_processes()
    _stop_groups([process.pid for process in processes if process.alive()])
    STACK_MANIFEST_PATH.unlink(missing_ok=True)
    if freed := prune_programs():
        print(f"test_stack: удалены одноразовые программы Sandbox, {freed / (1 << 30):.1f} ГиБ")
    if not quiet:
        print("test_stack: стек остановлен" if processes else "test_stack: манифест отсутствует, останавливать нечего")
    return 0


def cmd_status() -> int:
    processes = _read_manifest_processes()
    if not processes:
        print("test_stack: стек не запущен (нет манифеста)")
        return 1
    all_ok = True
    client = taskiq_redis()
    try:
        for stack_process in processes:
            alive = stack_process.alive()
            if stack_process.kind == "granian" and stack_process.port is not None:
                ready = alive and http_ready(
                    f"{stack_process.origin()}/health"
                )
                detail = f"port={stack_process.port}"
            elif stack_process.kind == "taskiq" and stack_process.stream_name is not None:
                ready = alive and taskiq_stream_ready(client, stack_process.stream_name)
                detail = f"stream={stack_process.stream_name}"
            else:
                ready = alive
                detail = ""
            status_text = "OK" if ready else "FAIL"
            all_ok = all_ok and ready
            print(
                f"  [{status_text}] {stack_process.name} "
                + f"(kind={stack_process.kind}, pid={stack_process.pid}, {detail})"
            )
    finally:
        client.close()
    return 0 if all_ok else 1


class _Args(argparse.Namespace):
    command: str = ""
    infra: bool = False
    dry_run: bool = False
    wait_for_stack: bool = False


def main() -> int:
    parser = argparse.ArgumentParser(description="Супервизор тестового стека платформы")
    _ = parser.add_argument("command", choices=("preflight", "up", "down", "status", "cleanup"))
    _ = parser.add_argument("--infra", action="store_true", help="Управлять также контейнерами стенда")
    _ = parser.add_argument("--dry-run", action="store_true")
    _ = parser.add_argument("--wait-for-stack", action="store_true", help="Дождаться освобождения стенда")
    args = parser.parse_args(namespace=_Args())
    if args.dry_run:
        if args.command != "cleanup":
            parser.error("--dry-run requires cleanup")
        return _cleanup(dry_run=True)
    if args.command == "status":
        return cmd_status()
    with acquire_stack(wait=args.wait_for_stack):
        if args.command == "cleanup":
            return _cleanup()
        if args.command == "preflight":
            _preflight()
            return 0
        if args.command == "up":
            # Interrupt readiness through cmd_up's cleanup, including services in separate sessions.
            previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
            try:
                result = cmd_up(infra=args.infra)
            finally:
                _ = signal.signal(signal.SIGTERM, previous)
            return result
        result = cmd_down()
        if result == 0 and args.infra:
            _ = subprocess.run(["make", "--no-print-directory", "_test-infra-down"], check=True)
        return result


if __name__ == "__main__":
    raise SystemExit(main())
