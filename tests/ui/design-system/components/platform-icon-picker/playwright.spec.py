"""Playwright L2 visual documentation for platform-icon-picker."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-icon-picker",
    variant="default",
    doc_slug="platform-icon-picker",
    title="Выбор иконки",
    title_en="Icon picker",
    description="Набор значков помогает отличать похожие разделы.",
    description_en="Choose icons to distinguish similar sections.",
)
@pytest.mark.asyncio
async def test_platform_icon_picker_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-icon-picker", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Выбор иконки",
        page=ui_kit_page.page,
        label_en="Icon picker",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните доступные значки",
        page=ui_kit_page.page,
        label_en="Compare the icon options",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
