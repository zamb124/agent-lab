"""Playwright L2 visual documentation for platform-picker-card."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-picker-card",
    variant="default",
    doc_slug="platform-picker-card",
    title="Карточка выбора",
    title_en="Selection card",
    description="Карточка объединяет название варианта и его описание.",
    description_en="A card pairs a choice with its description.",
)
@pytest.mark.asyncio
async def test_platform_picker_card_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-picker-card", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Карточка выбора",
        page=ui_kit_page.page,
        label_en="Selection card",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните варианты по описанию",
        page=ui_kit_page.page,
        label_en="Compare option descriptions",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
