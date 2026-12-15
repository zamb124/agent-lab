"""Playwright L2 visual documentation for platform-service-switcher-sheet."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-service-switcher-sheet",
    variant="default",
    doc_slug="platform-service-switcher-sheet",
    title="Меню всех сервисов",
    title_en="Mobile service switcher",
    description="На телефоне список сервисов открывается в нижней панели.",
    description_en="On a phone, the list of services opens from the bottom.",
)
@pytest.mark.asyncio
async def test_platform_service_switcher_sheet_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-service-switcher-sheet", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Меню всех сервисов",
        page=ui_kit_page.page,
        label_en="Mobile service switcher",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите сервис в панели",
        page=ui_kit_page.page,
        label_en="Find a service in the sheet",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
