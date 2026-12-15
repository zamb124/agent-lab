"""Playwright L2 visual documentation for platform-hover-card."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-hover-card",
    variant="default",
    doc_slug="platform-hover-card",
    title="Карточка при наведении",
    title_en="Hover card",
    description="При наведении рядом с элементом появляются дополнительные сведения.",
    description_en="Point to an item to see more information beside it.",
)
@pytest.mark.asyncio
async def test_platform_hover_card_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-hover-card", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Карточка при наведении",
        page=ui_kit_page.page,
        label_en="Hover card",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните карточку с исходным элементом",
        page=ui_kit_page.page,
        label_en="Match the card to its source",
        screenshot_name="default-verified",
        full_page=False,
        # Hover-карточка — floating-ui overlay: позиционируется от вьюпорта внутри
        # вложенного shadow root, осмысленной статичной цели для рамки нет.
        focus=None,
    )
