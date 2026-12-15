"""Playwright L2 visual documentation for platform-file-attachments."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-file-attachments",
    variant="default",
    doc_slug="platform-file-attachments",
    title="Прикреплённые файлы",
    title_en="Attachments",
    description="Список вложений помогает проверить файлы перед отправкой.",
    description_en="Check attached files before sending a message.",
)
@pytest.mark.asyncio
async def test_platform_file_attachments_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-file-attachments", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Прикреплённые файлы",
        page=ui_kit_page.page,
        label_en="Attachments",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте имена вложений",
        page=ui_kit_page.page,
        label_en="Verify attachment names",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
