"""Общие фикстуры desktop E2E: окно companion против настоящего `linnex-core`.

Фикстура `desktop` — строгая по умолчанию: A2A-проб установлен всегда, трафик
ядра пишется в JSONL, console error и pageerror роняют тест в teardown (исключения —
только явный `desktop.allow_console_error(...)` с причиной в тесте). При падении
evidence-pack в `reports/desktop/<nodeid>/` сохраняет консоль, кадры пробы,
трафик ядра и скриншот; зелёный прогон каталог чистит.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Generator
from pathlib import Path
from typing import cast

import pytest
import pytest_asyncio
from playwright.async_api import Page, ViewportSize

from core.types import JsonValue
from tests.ui.desktop.evidence import CoreTrafficLogger, EvidencePack
from tests.ui.desktop.harness import (
    A2A_PROBE_JS,
    CoreDriver,
    DesktopBridge,
    a2a_probe_entries,
    browser_login_approver,
    cleanup_mock_workspace,
    make_mock_workspace,
)
from tests.ui.harness import AppUI

_WINDOW = ViewportSize(width=1100, height=760)
_CALL_REPORT_KEY = pytest.StashKey[pytest.TestReport]()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item,
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Запоминает исход фазы call — фикстура читает его при teardown."""
    report = yield
    if report.when == "call":
        item.stash[_CALL_REPORT_KEY] = report
    return report


@pytest_asyncio.fixture
async def desktop_shell(
    request: pytest.FixtureRequest,
    ui_page_system: Page,
    frontend_shell: AppUI,
    tmp_path: Path,
    unique_id: str,
) -> AsyncIterator[DesktopBridge]:
    """Окно с мостом к настоящему ядру, temp-папкой и evidence-pack прогона.

    `device_name` уникален на тест: волны сессии этого окна помечаются только его
    именем, claim-изоляция сервера разводит параллельные прогоны без глобальной
    чистки индекса (`testing.mdc` § Параллельный прогон).
    """
    node = cast(pytest.Item, request.node)
    pack = EvidencePack(str(node.nodeid))
    workspace = make_mock_workspace()
    recording = node.get_closest_marker("scenario") is not None
    if recording:
        # Имя реальной рабочей папки видно под полем ввода на каждом кадре.
        workspace = workspace.rename(tmp_path / "Отчёты")
    traffic = CoreTrafficLogger(pack)
    driver = await CoreDriver.start(tmp_path, origin=frontend_shell.origin, traffic=traffic)
    bridge = DesktopBridge(
        ui_page_system,
        driver,
        host=frontend_shell.origin,
        workspace=workspace,
        device_name=f"Linnex Desktop · e2e · {unique_id}",
        approve_login=browser_login_approver(ui_page_system),
    )
    bridge.traffic_logger = traffic
    page = ui_page_system
    page.on(
        "console",
        lambda msg: bridge.console_messages.append(f"{msg.type}: {msg.text[:300]}")
        if msg.type == "error"
        else None,
    )
    page.on(
        "pageerror",
        lambda err: bridge.console_messages.append(f"pageerror: {str(err)[:300]}"),
    )
    _ = await page.add_init_script(A2A_PROBE_JS)
    await page.set_viewport_size(
        ViewportSize(width=1440, height=900) if recording else _WINDOW
    )
    try:
        bridge.start_dispatch_pump()
        try:
            yield bridge
        finally:
            await bridge.stop_dispatch_pump()
    finally:
        report = node.stash.get(_CALL_REPORT_KEY, None)
        failed = report is not None and bool(report.failed)
        errors = bridge.unexpected_console_errors()
        try:
            probe_entries = await a2a_probe_entries(page)
        except Exception as error:  # страница могла умереть вместе с тестом — артефакт важнее
            probe_entries = []
            pack.write_text("a2a-probe-error.txt", str(error))
        pack.write_json("a2a-probe.json", cast(JsonValue, probe_entries))
        try:
            screenshot = await page.screenshot()
            _ = pack.path("failure.png" if failed else "final.png").write_bytes(screenshot)
        except Exception as error:  # страница могла умереть — не прячем остальные артефакты
            pack.write_text("screenshot-error.txt", str(error))
        pack.write_text("console.log", "\n".join(bridge.console_messages) + "\n")
        await driver.close()
        cleanup_mock_workspace(workspace)
        pack.finish(failed=failed or bool(errors))
        if errors:
            pytest.fail(f"unexpected console errors: {errors[:4]}")


@pytest.fixture
def desktop(_ui_e2e_company_resources: None, desktop_shell: DesktopBridge) -> DesktopBridge:
    """Chat and workspace scenarios require the worker company's published flows."""
    _ = _ui_e2e_company_resources
    return desktop_shell
