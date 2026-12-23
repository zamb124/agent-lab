"""
Test scope — сквозная метка теста для маршрутизации MockLLM (только TESTING).

Каждый тест получает уникальный scope (`test_<hex>`), который едет по тем же
рельсам, что `request_id`/`trace_id`:

- HTTP: заголовок ``X-Test-Scope`` → лог-контекст (AccessLogMiddleware);
- исходящие HTTP: ServiceClient / A2AClient добавляют заголовок из лог-контекста;
- TaskIQ: label ``test_scope`` (kicker → LoggingMiddleware воркера);
- WebSocket: заголовок соединения → лог-контекст команд.

MockLLM читает scope из лог-контекста и работает строго со своей очередью
``mock_llm:responses:<scope>`` — никакого скана чужих ключей.

Event-driven side-effect (daily/period summary, note markdown format) при enqueue получает
``{parent_scope}:{kind}`` (см. ``side_effect_test_scope``), чтобы A2A/LLM
фона не снимал FIFO ``mock_llm:responses:<parent>``, который тест готовил
для note-analyze / flow.

E2E UI (Playwright): браузер шлёт ``X-Test-Scope`` на каждый тест
(``test_e2e_gwN_<id>``, см. ``tests/ui/e2e_worker.py``); pytest биндит тот же scope
для ``flows_seed_mock_llm``. Desktop/agent E2E без заголовка читает
``test_scope_default`` (ENV ``TEST_SCOPE_DEFAULT``, значение ``test_e2e_static``).

Вне TESTING слой мёртв: заголовок не читается, env не смотрится.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from core.ai.providers import LINNEX_LLM_AUTO_MODEL, LINNEX_LLM_PROVIDER
from core.config import get_settings, is_testing
from core.logging.attributes import LOG_TEST_SCOPE
from core.logging.context import bind_log_context, get_log_context

if TYPE_CHECKING:
    from core.clients.redis_client import RedisClient

TEST_SCOPE_HEADER = "X-Test-Scope"
TEST_SCOPE_DEFAULT_ENV = "TEST_SCOPE_DEFAULT"
TEST_SCOPE_STATIC_E2E = "test_e2e_static"
MOCK_LLM_SIDE_EFFECT_NETWORKLE_SUMMARY = "networkle_summary"
MOCK_LLM_SIDE_EFFECT_NOTE_MARKDOWN = "note_markdown"
MOCK_LLM_SIDE_EFFECT_NOTE_ANALYZE = "note_analyze"


def resolve_test_scope() -> str | None:
    """Текущий test scope: лог-контекст запроса, затем env-дефолт E2E-фазы."""
    value = get_log_context().get(LOG_TEST_SCOPE)
    if isinstance(value, str) and value.strip():
        return value.strip()
    if not is_testing():
        return None
    default_scope = get_settings().test_scope_default.strip()
    if default_scope == "":
        return None
    return default_scope


_SESSION_SCOPE_TTL_SECONDS = 6 * 3600


def live_test_model() -> tuple[str, str] | None:
    """Сетевой прогон разрешён только для явно привязанного одноразового scope."""
    if not is_testing():
        return None
    scope = get_log_context().get(LOG_TEST_SCOPE)
    if not isinstance(scope, str) or not scope:
        return None
    route = get_settings().test_live_routes.get(scope)
    if route is None:
        return None
    if re.fullmatch(r"test_e2e_live[0-9a-f]{32}", scope) is None:
        raise ValueError("A live model requires a dedicated test scope")
    if route == LINNEX_LLM_AUTO_MODEL:
        return LINNEX_LLM_PROVIDER, LINNEX_LLM_AUTO_MODEL
    provider, _, model = route.partition(":")
    if not provider or provider == LINNEX_LLM_PROVIDER or not model or model.startswith("mock-"):
        raise ValueError("Specify auto or a live provider:model pair")
    return provider, model


def session_test_scope_key(session_id: str) -> str:
    """Ключ реестра scope сессии; пустой session_id — ошибка."""
    if not session_id.strip():
        raise ValueError("session_test_scope_key: session_id must not be empty")
    return f"test_scope:session:{session_id.strip()}"


async def sync_session_test_scope(redis_client: RedisClient, session_id: str) -> None:
    """Scope — свойство сессии, а не запроса (только TESTING).

    Ingress с заголовком (браузер) запоминает scope сессии; ingress без него
    (внешний клиент вроде desktop core, коммитящий client_tool_results) восстанавливает
    scope в лог-контекст — enqueue резюме и MockLLM наследуют scope создателя сессии.
    Без реестра резюме уезжало в env-fallback ``test_scope_default`` и молча читало
    чужую/пустую очередь MockLLM. No-op вне TESTING и при пустом session_id.
    """
    if not is_testing() or not session_id.strip():
        return
    key = session_test_scope_key(session_id)
    bound = get_log_context().get(LOG_TEST_SCOPE)
    if isinstance(bound, str) and bound.strip():
        _ = await redis_client.setex(key, _SESSION_SCOPE_TTL_SECONDS, bound.strip())
        return
    stored = await redis_client.get(key)
    if stored is not None and stored.strip():
        bind_log_context(**{LOG_TEST_SCOPE: stored.strip()})


def side_effect_test_scope(test_scope: str, kind: str) -> str:
    """Scope фона, отдельный от FIFO MockLLM породившего теста."""
    scope = test_scope.strip()
    effect_kind = kind.strip()
    if not scope:
        raise ValueError('side_effect_test_scope: test_scope must not be empty')
    if not effect_kind:
        raise ValueError('side_effect_test_scope: kind must not be empty')
    if ":" in effect_kind:
        raise ValueError("side_effect_test_scope: kind must not contain ':'")
    return f"{scope}:{effect_kind}"


def mock_llm_side_effect_enqueue_labels(kind: str) -> dict[str, str] | None:
    """TaskIQ label test_scope для side-effect, либо None вне теста."""
    scope = resolve_test_scope()
    if scope is None:
        return None
    return {LOG_TEST_SCOPE: side_effect_test_scope(scope, kind)}
