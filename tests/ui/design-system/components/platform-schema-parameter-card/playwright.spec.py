"""Playwright L2 visual documentation for platform-schema-parameter-card."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-schema-parameter-card",
    variant="default",
    doc_slug="platform-schema-parameter-card",
    title="Карточка параметра",
    title_en="Parameter card",
    description="Карточка описывает один параметр схемы.",
    description_en="Each card describes a single schema parameter.",
)
@pytest.mark.asyncio
async def test_platform_schema_parameter_card_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-schema-parameter-card", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Карточка параметра",
        page=ui_kit_page.page,
        label_en="Parameter card",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте имя и тип параметра",
        page=ui_kit_page.page,
        label_en="Check the parameter name and type",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
