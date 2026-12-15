"""Playwright L2 visual documentation for platform-markdown-editor."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-markdown-editor",
    variant="default",
    doc_slug="platform-markdown-editor",
    title="Редактор заметок",
    title_en="Markdown editor",
    description="Markdown задаёт структуру текста с помощью знаков разметки.",
    description_en="Markdown uses plain text symbols to format a document.",
)
@pytest.mark.asyncio
async def test_platform_markdown_editor_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-markdown-editor", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Редактор заметок",
        page=ui_kit_page.page,
        label_en="Markdown editor",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте разметку заголовков",
        page=ui_kit_page.page,
        label_en="Review heading syntax",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
