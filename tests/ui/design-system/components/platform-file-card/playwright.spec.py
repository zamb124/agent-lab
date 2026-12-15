"""Playwright L2 visual documentation for platform-file-card."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-file-card",
    variant="default",
    doc_slug="platform-file-card",
    title="Карточка файла",
    title_en="File card",
    description="На карточке видны имя, тип и размер файла.",
    description_en="The card shows the file name, type and size.",
)
@pytest.mark.asyncio
async def test_platform_file_card_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-file-card", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Карточка файла",
        page=ui_kit_page.page,
        label_en="File card",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните значок и расширение",
        page=ui_kit_page.page,
        label_en="Compare the icon and extension",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
