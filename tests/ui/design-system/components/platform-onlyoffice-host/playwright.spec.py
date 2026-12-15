"""Playwright L2 visual documentation for platform-onlyoffice-host."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-onlyoffice-host",
    variant="default",
    doc_slug="platform-onlyoffice-host",
    title="Офисный редактор",
    title_en="Office editor",
    description="Документ открывается во встроенном редакторе ONLYOFFICE.",
    description_en="Documents open in the embedded ONLYOFFICE editor.",
)
@pytest.mark.asyncio
async def test_platform_onlyoffice_host_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-onlyoffice-host", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Офисный редактор",
        page=ui_kit_page.page,
        label_en="Office editor",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите панель редактирования",
        page=ui_kit_page.page,
        label_en="Locate the editing toolbar",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
