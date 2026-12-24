"""Подсказки и диагностика для UI E2E (общая папка ``tests/ui/e2e``)."""

from __future__ import annotations

import pytest
import pytest_asyncio
from playwright.async_api import Page

from tests.fixtures.emulators import EmulatorServer
from tests.ui.e2e.embed_host import EmbedSite
from tests.ui.e2e.flows_e2e_helpers import install_flow_bundle as install_flow_bundle
from tests.ui.e2e.storefront import feedback_storefront as feedback_storefront
from tests.ui.e2e.storefront import zoned_storefront as zoned_storefront
from tests.ui.harness import AppUI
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
def embed_site(
    emulator_server: EmulatorServer, page: Page, frontend_shell: AppUI, flows_shell: AppUI, unique_id: str,
    secrets_service: None, taskiq_worker: None,
) -> EmbedSite:
    _ = secrets_service, taskiq_worker
    page.set_default_timeout(8_000)
    return EmbedSite(emulator_server, page, frontend_shell, flows_shell, unique_id)
