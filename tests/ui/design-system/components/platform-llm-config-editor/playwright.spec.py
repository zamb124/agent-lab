"""Playwright L2 visual documentation for platform-llm-config-editor."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-llm-config-editor",
    variant="default",
    doc_slug="platform-llm-config-editor",
    title="Настройки модели ИИ",
    title_en="Model settings",
    description="Перед запуском агента проверьте модель и параметры генерации.",
    description_en="Review the model and generation settings before running the agent.",
)
@pytest.mark.asyncio
async def test_platform_llm_config_editor_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-llm-config-editor", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Настройки модели ИИ",
        page=ui_kit_page.page,
        label_en="Model settings",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте выбранную модель",
        page=ui_kit_page.page,
        label_en="Verify the selected model",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
