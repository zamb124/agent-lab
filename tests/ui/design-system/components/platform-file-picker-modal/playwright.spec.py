"""Playwright L2 visual documentation for platform-file-picker-modal."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-file-picker-modal",
    variant="default",
    doc_slug="platform-file-picker-modal",
    title="Окно выбора файла",
    title_en="File picker",
    description="Выберите документ из доступных файлов.",
    description_en="Pick a document from the available files.",
)
@pytest.mark.asyncio
async def test_platform_file_picker_modal_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-file-picker-modal", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Окно выбора файла",
        page=ui_kit_page.page,
        label_en="File picker",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте выбранный файл",
        page=ui_kit_page.page,
        label_en="Verify the selected file",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
