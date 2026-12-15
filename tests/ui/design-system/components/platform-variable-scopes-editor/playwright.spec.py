"""Playwright L2 visual documentation for platform-variable-scopes-editor."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-variable-scopes-editor",
    variant="default",
    doc_slug="platform-variable-scopes-editor",
    title="Области переменных",
    title_en="Variable scopes",
    description="Область действия определяет, где доступна переменная.",
    description_en="Scope determines where a variable is available.",
)
@pytest.mark.asyncio
async def test_platform_variable_scopes_editor_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-variable-scopes-editor", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Области переменных",
        page=ui_kit_page.page,
        label_en="Variable scopes",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте выбранную область",
        page=ui_kit_page.page,
        label_en="Review the selected scope",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
