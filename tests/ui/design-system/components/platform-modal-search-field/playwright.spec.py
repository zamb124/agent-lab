"""Playwright L2 visual documentation for platform-modal-search-field."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-modal-search-field",
    variant="default",
    doc_slug="platform-modal-search-field",
    title="Поиск внутри окна",
    title_en="Search in a dialog",
    description="Введите часть названия, чтобы сократить список в окне.",
    description_en="Type part of a name to narrow the list in the dialog.",
)
@pytest.mark.asyncio
async def test_platform_modal_search_field_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-modal-search-field", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Поиск внутри окна",
        page=ui_kit_page.page,
        label_en="Search in a dialog",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте текст запроса",
        page=ui_kit_page.page,
        label_en="Check the search text",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
