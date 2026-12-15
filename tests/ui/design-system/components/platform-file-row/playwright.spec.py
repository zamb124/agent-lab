"""Playwright L2 visual documentation for platform-file-row."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-file-row",
    variant="default",
    doc_slug="platform-file-row",
    title="Строка файла",
    title_en="File row",
    description="В списке каждому файлу соответствует отдельная строка.",
    description_en="Each row in the list describes one file.",
)
@pytest.mark.asyncio
async def test_platform_file_row_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-file-row", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Строка файла",
        page=ui_kit_page.page,
        label_en="File row",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите действия в строке",
        page=ui_kit_page.page,
        label_en="Locate row actions",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
