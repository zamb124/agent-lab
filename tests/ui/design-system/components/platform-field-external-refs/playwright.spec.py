"""Playwright L2 visual documentation for platform-field-external-refs."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field-external-refs",
    variant="default",
    doc_slug="platform-field-external-refs",
    title="Поле связей",
    title_en="Reference field",
    description="Через это поле запись связывают с другими объектами.",
    description_en="This field links a record to other items.",
)
@pytest.mark.asyncio
async def test_platform_field_external_refs_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-field-external-refs", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Поле связей",
        page=ui_kit_page.page,
        label_en="Reference field",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте связанные записи",
        page=ui_kit_page.page,
        label_en="Check linked records",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
