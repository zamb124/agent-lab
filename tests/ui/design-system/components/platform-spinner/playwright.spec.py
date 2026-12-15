"""Playwright L2 visual documentation for platform-spinner."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-spinner",
    variant="default",
    doc_slug="platform-spinner",
    title="Индикатор загрузки",
    title_en="Loading indicator",
    description="Индикатор показывает, что приложение ждёт завершения операции.",
    description_en="The indicator appears while the app waits for an operation to finish.",
)
@pytest.mark.asyncio
async def test_platform_spinner_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-spinner", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Индикатор загрузки",
        page=ui_kit_page.page,
        label_en="Loading indicator",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите область загрузки",
        page=ui_kit_page.page,
        label_en="Identify the area being loaded",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
