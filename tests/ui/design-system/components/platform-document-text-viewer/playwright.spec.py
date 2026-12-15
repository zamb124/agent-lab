"""Playwright L2 visual documentation for platform-document-text-viewer."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-document-text-viewer",
    variant="default",
    doc_slug="platform-document-text-viewer",
    title="Просмотр текстовых документов",
    title_en="Text file viewer",
    description="Текстовый файл открывается для чтения прямо в приложении.",
    description_en="Read the contents of a text file inside the app.",
)
@pytest.mark.asyncio
async def test_platform_document_text_viewer_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-document-text-viewer", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Просмотр текстовых документов",
        page=ui_kit_page.page,
        label_en="Text file viewer",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте первые строки",
        page=ui_kit_page.page,
        label_en="Read the opening lines",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
