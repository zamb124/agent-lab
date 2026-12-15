"""Playwright L2 visual documentation for platform-resizable-split."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-resizable-split",
    variant="default",
    doc_slug="platform-resizable-split",
    title="Разделённая панель",
    title_en="Adjustable panes",
    description="Перетащите границу, чтобы дать одной из областей больше места.",
    description_en="Drag the divider to make more room for either pane.",
)
@pytest.mark.asyncio
async def test_platform_resizable_split_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-resizable-split", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Разделённая панель",
        page=ui_kit_page.page,
        label_en="Adjustable panes",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите разделитель областей",
        page=ui_kit_page.page,
        label_en="Locate the divider",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
