"""Playwright L2 visual documentation for platform-document-viewer-host."""

from __future__ import annotations

import pytest
from playwright.async_api import expect

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-document-viewer-host",
    variant="default",
    doc_slug="platform-document-viewer-host",
    title="Окно просмотра документа",
    title_en="Document preview",
    description="Способ просмотра зависит от формата открытого файла.",
    description_en="The file format determines how the document appears.",
)
@pytest.mark.asyncio
async def test_platform_document_viewer_host_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-document-viewer-host", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await expect(root.locator("platform-code-editor")).to_contain_text("Договор поставки")
    await component_doc.step(
        "Окно просмотра документа",
        page=ui_kit_page.page,
        label_en="Document preview",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните имя и содержимое документа",
        page=ui_kit_page.page,
        label_en="Check the document name against its contents",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
