"""Playwright L2 visual documentation for platform-zone-address-panel."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-zone-address-panel",
    variant="default",
    doc_slug="platform-zone-address-panel",
    title="Панель адресов и зон",
    title_en="Delivery area",
    description="Зона на карте определяет, какие адреса входят в область доставки.",
    description_en="The mapped delivery area determines which addresses are covered.",
)
@pytest.mark.asyncio
async def test_platform_zone_address_panel_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-zone-address-panel", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Панель адресов и зон",
        page=ui_kit_page.page,
        label_en="Delivery area",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте адрес с границей зоны",
        page=ui_kit_page.page,
        label_en="Check the address against the boundary",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
