"""Playwright L2 visual documentation for platform-llm-context-editor."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-llm-context-editor",
    variant="default",
    doc_slug="platform-llm-context-editor",
    title="Контекст агента",
    title_en="Model context",
    description="Контекст задаёт сведения, которые модель получит вместе с запросом.",
    description_en="Context supplies information alongside the prompt.",
)
@pytest.mark.asyncio
async def test_platform_llm_context_editor_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-llm-context-editor", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Контекст агента",
        page=ui_kit_page.page,
        label_en="Model context",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте состав контекста",
        page=ui_kit_page.page,
        label_en="Review the context entries",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
