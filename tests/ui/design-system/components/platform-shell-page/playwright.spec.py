"""Playwright L2 visual documentation for platform-shell-page."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-shell-page",
    variant="default",
    doc_slug="platform-shell-page",
    title="Страница платформы",
    title_en="Page layout",
    description="Навигация и рабочая область занимают разные части страницы.",
    description_en="Navigation and content occupy separate areas on the page.",
)
@pytest.mark.asyncio
async def test_platform_shell_page_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-shell-page", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Страница платформы",
        page=ui_kit_page.page,
        label_en="Page layout",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите основную область страницы",
        page=ui_kit_page.page,
        label_en="Locate the main content area",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
