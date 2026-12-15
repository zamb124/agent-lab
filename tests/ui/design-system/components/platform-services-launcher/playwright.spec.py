"""Playwright L2 visual documentation for platform-services-launcher."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-services-launcher",
    variant="default",
    doc_slug="platform-services-launcher",
    title="Запуск сервисов",
    title_en="App launcher",
    description="Каждая плитка открывает отдельный сервис.",
    description_en="Each tile opens a service.",
)
@pytest.mark.asyncio
async def test_platform_services_launcher_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-services-launcher", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Запуск сервисов",
        page=ui_kit_page.page,
        label_en="App launcher",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сопоставьте значок с названием сервиса",
        page=ui_kit_page.page,
        label_en="Match the icon to its service",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
