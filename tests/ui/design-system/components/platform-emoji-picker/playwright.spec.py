"""Playwright L2 visual documentation for platform-emoji-picker."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-emoji-picker",
    variant="default",
    doc_slug="platform-emoji-picker",
    title="Выбор эмодзи",
    title_en="Emoji picker",
    description="Панель позволяет вставить эмодзи в сообщение.",
    description_en="Choose an emoji to insert into a message.",
)
@pytest.mark.asyncio
async def test_platform_emoji_picker_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-emoji-picker", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Выбор эмодзи",
        page=ui_kit_page.page,
        label_en="Emoji picker",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите нужный символ",
        page=ui_kit_page.page,
        label_en="Locate an emoji",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
