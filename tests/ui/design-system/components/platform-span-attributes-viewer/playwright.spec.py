"""Playwright L2 visual documentation for platform-span-attributes-viewer."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-span-attributes-viewer",
    variant="default",
    doc_slug="platform-span-attributes-viewer",
    title="Детали операции",
    title_en="Operation attributes",
    description="Атрибуты содержат сведения об отдельной операции в трассировке.",
    description_en="Attributes describe a single operation in a trace.",
)
@pytest.mark.asyncio
async def test_platform_span_attributes_viewer_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-span-attributes-viewer", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Детали операции",
        page=ui_kit_page.page,
        label_en="Operation attributes",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сопоставьте атрибут с его значением",
        page=ui_kit_page.page,
        label_en="Match an attribute to its value",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
