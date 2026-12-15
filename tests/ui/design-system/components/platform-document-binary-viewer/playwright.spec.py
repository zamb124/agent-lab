"""Playwright L2 visual documentation for platform-document-binary-viewer."""

from __future__ import annotations

import pytest
from playwright.async_api import expect

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-document-binary-viewer",
    variant="default",
    doc_slug="platform-document-binary-viewer",
    title="Просмотр файла любого типа",
    title_en="File information",
    description="Если просмотр недоступен, проверьте сведения о файле перед скачиванием.",
    description_en="When a preview is unavailable, check the file details before downloading.",
)
@pytest.mark.asyncio
async def test_platform_document_binary_viewer_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-document-binary-viewer", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await expect(root.get_by_role("link")).to_have_attribute("download", "Логотип.svg")
    await component_doc.step(
        "Просмотр файла любого типа",
        page=ui_kit_page.page,
        label_en="File information",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте имя файла",
        page=ui_kit_page.page,
        label_en="Verify the filename",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
