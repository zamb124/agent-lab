"""Playwright L2 visual documentation for platform-file-table."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-file-table",
    variant="default",
    doc_slug="platform-file-table",
    title="Таблица файлов",
    title_en="File table",
    description="По столбцам таблицы удобно сравнивать свойства файлов.",
    description_en="Compare file properties across table columns.",
)
@pytest.mark.asyncio
async def test_platform_file_table_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-file-table", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Таблица файлов",
        page=ui_kit_page.page,
        label_en="File table",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните сведения о файлах",
        page=ui_kit_page.page,
        label_en="Compare file details",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
