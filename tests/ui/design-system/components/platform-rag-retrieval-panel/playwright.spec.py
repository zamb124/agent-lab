"""Playwright L2 visual documentation for platform-rag-retrieval-panel."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-rag-retrieval-panel",
    variant="default",
    doc_slug="platform-rag-retrieval-panel",
    title="Панель поиска по знаниям",
    title_en="Retrieved passages",
    description="Поиск подбирает фрагменты документов для ответа агента.",
    description_en="Search retrieves document passages for the agent’s reply.",
)
@pytest.mark.asyncio
async def test_platform_rag_retrieval_panel_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-rag-retrieval-panel", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Панель поиска по знаниям",
        page=ui_kit_page.page,
        label_en="Retrieved passages",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте отрывок с источником",
        page=ui_kit_page.page,
        label_en="Match a passage to its source",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
