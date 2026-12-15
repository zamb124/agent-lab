"""Playwright L2 visual documentation for platform-services-modal."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-services-modal",
    variant="default",
    doc_slug="platform-services-modal",
    title="Окно сервисов",
    title_en="Services window",
    description="Окно каталога помогает выбрать продукт для работы.",
    description_en="Use the catalog window to choose a product.",
)
@pytest.mark.asyncio
async def test_platform_services_modal_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-services-modal", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Окно сервисов",
        page=ui_kit_page.page,
        label_en="Services window",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите продукт по названию",
        page=ui_kit_page.page,
        label_en="Look up a product by name",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
