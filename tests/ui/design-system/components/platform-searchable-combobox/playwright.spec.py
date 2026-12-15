"""Playwright L2 visual documentation for platform-searchable-combobox."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-searchable-combobox",
    variant="default",
    doc_slug="platform-searchable-combobox",
    title="Выбор с поиском",
    title_en="Searchable list",
    description="Введите несколько букв, чтобы найти вариант в длинном списке.",
    description_en="Type a few letters to find an option in a long list.",
)
@pytest.mark.asyncio
async def test_platform_searchable_combobox_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-searchable-combobox", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Выбор с поиском",
        page=ui_kit_page.page,
        label_en="Searchable list",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте совпадения в списке",
        page=ui_kit_page.page,
        label_en="Review matching options",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
