"""Playwright L2 visual documentation for platform-top-bar."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-top-bar",
    variant="default",
    doc_slug="platform-top-bar",
    title="Верхняя панель на телефоне",
    title_en="Top bar",
    description="Верхняя панель показывает, где вы находитесь и какие действия доступны.",
    description_en="The top bar identifies the current page and its actions.",
)
@pytest.mark.asyncio
async def test_platform_top_bar_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-top-bar", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Верхняя панель на телефоне",
        page=ui_kit_page.page,
        label_en="Top bar",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте заголовок страницы",
        page=ui_kit_page.page,
        label_en="Check the page heading",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
