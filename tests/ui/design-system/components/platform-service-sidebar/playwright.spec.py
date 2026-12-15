"""Playwright L2 visual documentation for platform-service-sidebar."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-service-sidebar",
    variant="default",
    doc_slug="platform-service-sidebar",
    title="Боковая панель сервиса",
    title_en="Service navigation",
    description="На боковой панели собраны разделы открытого сервиса.",
    description_en="The sidebar lists sections of the current service.",
)
@pytest.mark.asyncio
async def test_platform_service_sidebar_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-service-sidebar", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Боковая панель сервиса",
        page=ui_kit_page.page,
        label_en="Service navigation",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите активный раздел сервиса",
        page=ui_kit_page.page,
        label_en="Find the active service section",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
