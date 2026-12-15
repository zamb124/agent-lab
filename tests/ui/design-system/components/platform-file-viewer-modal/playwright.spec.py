"""Playwright L2 visual documentation for platform-file-viewer-modal."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-file-viewer-modal",
    variant="default",
    doc_slug="platform-file-viewer-modal",
    title="Просмотр файла во весь экран",
    title_en="File preview window",
    description="Окно просмотра открывается поверх списка файлов.",
    description_en="The file preview opens over the list.",
)
@pytest.mark.asyncio
async def test_platform_file_viewer_modal_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-file-viewer-modal", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Просмотр файла во весь экран",
        page=ui_kit_page.page,
        label_en="File preview window",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте заголовок окна",
        page=ui_kit_page.page,
        label_en="Verify the preview title",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
