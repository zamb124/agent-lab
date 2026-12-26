"""Playwright L2 visual documentation for platform-document-image-viewer."""

from __future__ import annotations

import pytest
from playwright.async_api import Locator, expect

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-document-image-viewer",
    variant="default",
    doc_slug="platform-document-image-viewer",
    title="Просмотр изображений",
    title_en="Image viewer",
    description="В окне просмотра можно проверить изображение перед отправкой.",
    description_en="Preview the image before you share it.",
)
@pytest.mark.asyncio
async def test_platform_document_image_viewer_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-document-image-viewer", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    image: Locator = root.locator("img")
    await expect(image).to_be_visible()
    # The SVG uses a square viewBox without a fixed pixel size.
    assert await image.evaluate(
        "async img => { await img.decode(); return img.naturalWidth > 0 && img.naturalWidth === img.naturalHeight; }"
    ) is True
    await component_doc.step(
        "Просмотр изображений",
        page=ui_kit_page.page,
        label_en="Image viewer",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте содержимое изображения",
        page=ui_kit_page.page,
        label_en="Inspect the image",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
