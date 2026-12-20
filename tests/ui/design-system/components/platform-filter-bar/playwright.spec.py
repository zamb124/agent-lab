"""Mobile filter panel and persisted selection."""

import pytest
from playwright.async_api import expect

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-filter-bar",
    variant="default",
    doc_slug="platform-filter-bar",
    title="Панель фильтров",
    title_en="Filter bar",
    description="Поиск и дополнительные условия в узкой панели.",
    description_en="Search and extra filters in a narrow panel.",
)
@pytest.mark.asyncio
async def test_filter_bar(ui_kit_page, component_doc: ComponentDocRecorder) -> None:
    page = ui_kit_page.page
    await ui_kit_page.load("platform-filter-bar", "default")
    await ui_kit_page.wait_rendered()
    root = ui_kit_page.root_locator
    toggle = root.locator("button[aria-controls='filters']")
    author = root.locator("platform-field:not([slot])")
    await expect(root.locator("[slot='search']")).to_be_visible()
    await expect(author).to_be_hidden()
    await expect(toggle).to_contain_text("1")
    await component_doc.step(
        "Панель фильтров", page=page, label_en="Filter bar",
        screenshot_name="filter-count", focus=None,
    )
    await toggle.click()
    await expect(toggle).to_have_attribute("aria-expanded", "true")
    await expect(author.locator("input")).to_have_value("Анна Иванова")
    await component_doc.step(
        "Проверьте выбранного автора", page=page, label_en="Check the selected author",
        screenshot_name="filter-author", full_page=False, focus=root,
    )
