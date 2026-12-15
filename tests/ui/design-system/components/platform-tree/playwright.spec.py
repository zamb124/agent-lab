"""Playwright L2 visual documentation for platform-tree."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-tree",
    variant="default",
    doc_slug="platform-tree",
    title="Дерево",
    title_en="Tree view",
    description="Отступы показывают, какие элементы вложены друг в друга.",
    description_en="Indentation shows which items belong to a parent.",
)
@pytest.mark.asyncio
async def test_platform_tree_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-tree", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Дерево",
        page=ui_kit_page.page,
        label_en="Tree view",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите дочерние элементы",
        page=ui_kit_page.page,
        label_en="Identify child items",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
