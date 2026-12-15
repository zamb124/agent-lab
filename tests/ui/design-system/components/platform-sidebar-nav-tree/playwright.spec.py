"""Playwright L2 visual documentation for platform-sidebar-nav-tree."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-sidebar-nav-tree",
    variant="default",
    doc_slug="platform-sidebar-nav-tree",
    title="Дерево разделов",
    title_en="Navigation tree",
    description="Вложенные разделы расположены под родительскими пунктами.",
    description_en="Child sections sit under their parent items.",
)
@pytest.mark.asyncio
async def test_platform_sidebar_nav_tree_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-sidebar-nav-tree", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Дерево разделов",
        page=ui_kit_page.page,
        label_en="Navigation tree",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проследите путь по ветке",
        page=ui_kit_page.page,
        label_en="Follow a branch",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
