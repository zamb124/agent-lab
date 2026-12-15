"""Playwright L2 visual documentation for platform-json-tree."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-json-tree",
    variant="default",
    doc_slug="platform-json-tree",
    title="Дерево данных",
    title_en="JSON tree",
    description="Вложенные объекты JSON можно раскрывать по одному.",
    description_en="Expand nested JSON objects one at a time.",
)
@pytest.mark.asyncio
async def test_platform_json_tree_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-json-tree", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Дерево данных",
        page=ui_kit_page.page,
        label_en="JSON tree",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проследите путь до значения",
        page=ui_kit_page.page,
        label_en="Trace the path to a value",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
