"""Playwright L2 visual documentation for platform-bottom-sheet-stack."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-bottom-sheet-stack",
    variant="default",
    doc_slug="platform-bottom-sheet-stack",
    title="Стек нижних шторок",
    title_en="Nested sheets",
    description="Следующая панель открывается поверх предыдущей.",
    description_en="A new sheet opens on top of the previous one.",
)
@pytest.mark.asyncio
async def test_platform_bottom_sheet_stack_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-bottom-sheet-stack", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Стек нижних шторок",
        page=ui_kit_page.page,
        label_en="Nested sheets",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Определите, какая панель открыта последней",
        page=ui_kit_page.page,
        label_en="Identify the top sheet",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
