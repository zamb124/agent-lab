"""Visual contract for the shared history controls."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-llm-compaction-editor",
    variant="default",
    doc_slug="platform-llm-compaction-editor",
    title="История и сжатие",
    title_en="History and compaction",
    description="Проверьте, когда агент сократит результаты инструментов и обновит сводку.",
    description_en="Check when the agent will trim tool results and update the conversation summary.",
)
@pytest.mark.asyncio
async def test_history_thresholds(ui_kit_page, component_doc: ComponentDocRecorder) -> None:
    await ui_kit_page.load("platform-llm-compaction-editor", "default")
    await ui_kit_page.wait_rendered()
    root = ui_kit_page.root_locator
    await component_doc.step(
        "Проверьте режим сжатия истории", label_en="Check the history mode",
        page=ui_kit_page.page, screenshot_name="history-mode", focus=None,
    )
    await root.locator("glass-button").first.click()
    await root.get_by_role("meter").wait_for()
    assert await root.locator("platform-field[type=text]").is_visible()
    await component_doc.step(
        "Сравните пороги и проверьте число последних реплик",
        label_en="Compare thresholds and review how many messages to keep",
        page=ui_kit_page.page, screenshot_name="history-rules", full_page=False, focus=root,
    )
