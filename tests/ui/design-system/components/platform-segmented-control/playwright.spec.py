"""Playwright L2 visual documentation for platform-segmented-control."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-segmented-control",
    variant="default",
    doc_slug="platform-segmented-control",
    title="Переключатель разделов",
    title_en="Mode selector",
    description="Рядом показаны все доступные режимы работы.",
    description_en="Available modes appear side by side.",
)
@pytest.mark.asyncio
async def test_platform_segmented_control_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-segmented-control", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Переключатель разделов",
        page=ui_kit_page.page,
        label_en="Mode selector",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Определите выбранный режим",
        page=ui_kit_page.page,
        label_en="Identify the selected mode",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
