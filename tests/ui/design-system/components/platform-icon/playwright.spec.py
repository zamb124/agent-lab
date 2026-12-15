"""Playwright L2 visual documentation for platform-icon."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-icon",
    variant="default",
    doc_slug="platform-icon",
    title="Иконка",
    title_en="Icon",
    description="Значок обозначает действие или тип объекта.",
    description_en="An icon represents an action or item type.",
)
@pytest.mark.asyncio
async def test_platform_icon_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-icon", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Иконка",
        page=ui_kit_page.page,
        label_en="Icon",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Рассмотрите форму значка",
        page=ui_kit_page.page,
        label_en="Inspect the icon shape",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
