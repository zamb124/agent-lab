"""Playwright L2 visual documentation for platform-schema-editor."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-schema-editor",
    variant="default",
    doc_slug="platform-schema-editor",
    title="Редактор структуры",
    title_en="Schema editor",
    description="Схема определяет названия полей и типы значений.",
    description_en="A schema defines field names and value types.",
)
@pytest.mark.asyncio
async def test_platform_schema_editor_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-schema-editor", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Редактор структуры",
        page=ui_kit_page.page,
        label_en="Schema editor",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте тип каждого поля",
        page=ui_kit_page.page,
        label_en="Review the field types",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
