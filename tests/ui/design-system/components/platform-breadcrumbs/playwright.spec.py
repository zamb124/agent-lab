"""Playwright L2 visual documentation for platform-breadcrumbs."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-breadcrumbs",
    variant="default",
    doc_slug="platform-breadcrumbs",
    title="Хлебные крошки",
    title_en="Breadcrumbs",
    description="Цепочка ссылок показывает путь от раздела к текущей странице.",
    description_en="The trail shows the path from a section to the current page.",
)
@pytest.mark.asyncio
async def test_platform_breadcrumbs_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-breadcrumbs", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Хлебные крошки",
        page=ui_kit_page.page,
        label_en="Breadcrumbs",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите ссылку на родительский раздел",
        page=ui_kit_page.page,
        label_en="Locate the parent section",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
