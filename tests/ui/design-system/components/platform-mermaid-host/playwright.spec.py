"""Playwright L2 visual documentation for platform-mermaid-host."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-mermaid-host",
    variant="default",
    doc_slug="platform-mermaid-host",
    title="Схемы и диаграммы",
    title_en="Mermaid diagrams",
    description="Схема показывает связи между этапами процесса.",
    description_en="A diagram shows how the stages of a process connect.",
)
@pytest.mark.asyncio
async def test_platform_mermaid_host_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-mermaid-host", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Схемы и диаграммы",
        page=ui_kit_page.page,
        label_en="Mermaid diagrams",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проследите направление стрелок",
        page=ui_kit_page.page,
        label_en="Follow the arrows",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
