"""Playwright L2 visual documentation for platform-empty-state."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-empty-state",
    variant="default",
    doc_slug="platform-empty-state",
    title="Пустой раздел",
    title_en="Empty state",
    description="Когда список пуст, пояснение помогает понять, с чего начать.",
    description_en="An empty list includes guidance on how to get started.",
)
@pytest.mark.asyncio
async def test_platform_empty_state_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-empty-state", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Пустой раздел",
        page=ui_kit_page.page,
        label_en="Empty state",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Прочитайте подсказку под заголовком",
        page=ui_kit_page.page,
        label_en="Read the guidance below the heading",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
