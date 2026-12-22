"""Подсказки и диагностика для UI E2E (общая папка ``tests/ui/e2e``)."""

from __future__ import annotations

import inspect

import pytest
import pytest_asyncio

from core.logging import get_logger
from tests.hang_guard import bounded_call
from tests.ui.e2e.storefront import feedback_storefront as feedback_storefront
from tests.ui.e2e.storefront import zoned_storefront as zoned_storefront
from tests.ui.perf.collector import (
    UiPerfCollector,
    reset_current_collector,
    set_current_collector,
)

# Жёсткий бюджет UI E2E: сломанный locator/ожидание не должны жечь минуты.
# Дольше — opt-in `scenario(timeout_seconds=N)` и/или `@pytest.mark.timeout(N)` (15..360).
_UI_E2E_TIMEOUT_SECONDS = 15
_UI_E2E_MAX_TIMEOUT_SECONDS = 360


def _is_ui_e2e_item(item: pytest.Item) -> bool:
    path = str(getattr(item, "path", "") or getattr(item, "fspath", ""))
    return "/tests/ui/e2e/" in path.replace("\\", "/")


def _resolve_ui_e2e_timeout_seconds(item: pytest.Item) -> int:
    """Берём max(scenario.timeout_seconds, @timeout), если оба в диапазоне 15..300."""
    candidates: list[int] = []
    scenario = item.get_closest_marker("scenario")
    requested = None if scenario is None else scenario.kwargs.get("timeout_seconds")
    if (
        isinstance(requested, int)
        and not isinstance(requested, bool)
        and _UI_E2E_TIMEOUT_SECONDS <= requested <= _UI_E2E_MAX_TIMEOUT_SECONDS
    ):
        candidates.append(requested)
    timeout_marker = item.get_closest_marker("timeout")
    if timeout_marker is not None and timeout_marker.args:
        mark_timeout = timeout_marker.args[0]
        if (
            isinstance(mark_timeout, int)
            and not isinstance(mark_timeout, bool)
            and _UI_E2E_TIMEOUT_SECONDS <= mark_timeout <= _UI_E2E_MAX_TIMEOUT_SECONDS
        ):
            candidates.append(mark_timeout)
    if candidates:
        return max(candidates)
    return _UI_E2E_TIMEOUT_SECONDS


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Политика UI E2E: дефолт 15s; scenario(timeout_seconds) или @timeout(N) для длинных."""
    _ = config
    for item in items:
        if not _is_ui_e2e_item(item):
            continue
        seconds = _resolve_ui_e2e_timeout_seconds(item)
        item.add_marker(pytest.mark.timeout(seconds, func_only=True), append=False)
        if isinstance(item, pytest.Function) and inspect.iscoroutinefunction(item.obj):
            # Keep the last half second for cancellation before the hard process deadline.
            item.obj = bounded_call(item.obj, seconds - 0.5)


@pytest_asyncio.fixture(autouse=True)
async def ui_perf_collector(request: pytest.FixtureRequest):
    """Собирает сеть/navigation/long tasks в artifacts/ui-perf/ на каждый UI E2E тест."""
    if not _is_ui_e2e_item(request.node):
        yield None
        return
    collector = UiPerfCollector(request.node.nodeid)
    token = set_current_collector(collector)
    try:
        yield collector
    finally:
        try:
            await collector.finalize()
        finally:
            reset_current_collector(token)


@pytest.fixture
def embed_browser_http_stack_ready(
    flows_service,
    frontend_service,
    secrets_service,
    taskiq_worker,
):
    """Сразу после неё начинается тело теста — до этого живёт большая часть ожидания."""
    _ = secrets_service
    log = get_logger(__name__)
    log.info(
        "embed_browser_e2e: HTTP flows (9001) + frontend (9004) и taskiq готовы; "
        "первый холодный старт flows может занимать до startup_wait см. "
        "tests/fixtures/services.py"
    )
    yield
