"""Playwright L2 visual documentation for platform-field-number."""

from __future__ import annotations

import pytest
from playwright.async_api import expect

from tests.ui.design_system_doc import ComponentDocRecorder, ComponentPreview


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field-number",
    variant="default",
    doc_slug="platform-field-number",
    title="Числовое поле",
    title_en="Number field",
    description_en="Increase the quantity from 15 to 16 using the button on the right. You can also type a number directly.",
    description="Увеличьте количество с 15 до 16 кнопкой справа. Для точного ввода можно набрать число с клавиатуры.",
)
@pytest.mark.asyncio
async def test_platform_field_number_default_gallery(
    ui_kit_page: ComponentPreview,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.page.set_viewport_size({"width": 560, "height": 160})
    await ui_kit_page.load("platform-field-number", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    value = root.locator("input")
    await expect(value).to_have_value("15")
    await expect(root.locator("button")).to_have_count(2)
    await component_doc.step(
        "Найдите кнопки справа от количества",
        page=ui_kit_page.page,
        label_en="Find the buttons to the right of the quantity",
        screenshot_name="default-visible",
        focus=None,
        details="Сейчас в поле 15. Чтобы добавить одну единицу, нажмите «+». Кнопка «−» уменьшает количество.",
        details_en="The quantity is 15. Press + to add one item. Press − to subtract one.",
    )
    await root.locator("button").last.click()
    await expect(value).to_have_value("16")
    await component_doc.step(
        "Проверьте новое количество",
        page=ui_kit_page.page,
        label_en="Check the new quantity",
        screenshot_name="default-verified",
        full_page=False,
        focus=None,
        details="Теперь в поле 16. Для следующей правки можно поставить курсор в поле и нажать ↑ или ↓.",
        details_en="The quantity is now 16. You can also focus the field and press ↑ or ↓ to adjust it.",
    )
