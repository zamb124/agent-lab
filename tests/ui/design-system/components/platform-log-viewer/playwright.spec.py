"""Playwright L2 visual documentation for platform-log-viewer."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-log-viewer",
    variant="default",
    doc_slug="platform-log-viewer",
    title="Просмотр журнала",
    title_en="Log viewer",
    description="Записи журнала помогают восстановить последовательность событий.",
    description_en="Log entries show the order in which events occurred.",
)
@pytest.mark.asyncio
async def test_platform_log_viewer_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-log-viewer", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Просмотр журнала",
        page=ui_kit_page.page,
        label_en="Log viewer",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите нужное событие по времени",
        page=ui_kit_page.page,
        label_en="Locate an event by time",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
