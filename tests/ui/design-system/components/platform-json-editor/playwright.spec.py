"""Playwright L2 visual documentation for platform-json-editor."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-json-editor",
    variant="default",
    doc_slug="platform-json-editor",
    title="Редактор JSON",
    title_en="JSON editor",
    description="Подсветка отделяет ключи от значений в настройках JSON.",
    description_en="Highlighting distinguishes JSON keys from their values.",
)
@pytest.mark.asyncio
async def test_platform_json_editor_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-json-editor", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Редактор JSON",
        page=ui_kit_page.page,
        label_en="JSON editor",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте скобки и кавычки",
        page=ui_kit_page.page,
        label_en="Check brackets and quotes",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
