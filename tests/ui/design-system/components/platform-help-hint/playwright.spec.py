"""Playwright L2 visual documentation for platform-help-hint."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-help-hint",
    variant="default",
    doc_slug="platform-help-hint",
    title="Знак вопроса-подсказка",
    title_en="Help hint",
    description="Короткое пояснение уточняет смысл настройки.",
    description_en="A brief hint explains what a setting does.",
)
@pytest.mark.asyncio
async def test_platform_help_hint_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-help-hint", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Знак вопроса-подсказка",
        page=ui_kit_page.page,
        label_en="Help hint",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Прочитайте пояснение к настройке",
        page=ui_kit_page.page,
        label_en="Read the setting hint",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
