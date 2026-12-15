"""Playwright L2 visual documentation for platform-bottom-sheet."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-bottom-sheet",
    variant="default",
    doc_slug="platform-bottom-sheet",
    title="Нижняя шторка",
    title_en="Bottom sheet",
    description="Панель открывается снизу поверх текущей страницы.",
    description_en="A panel slides up over the current page.",
)
@pytest.mark.asyncio
async def test_platform_bottom_sheet_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-bottom-sheet", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Нижняя шторка",
        page=ui_kit_page.page,
        label_en="Bottom sheet",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Посмотрите доступные действия",
        page=ui_kit_page.page,
        label_en="Review the sheet actions",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
