"""Show the scoped price before the user commits to an action."""

import pytest
from playwright.async_api import expect

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-price-chip",
    variant="default",
    doc_slug="platform-price-chip",
    title="Стоимость для компании",
    title_en="Company pricing",
    description="Проверьте цену минуты записи и стоимость двадцати минут до включения записи.",
    description_en="Check the per-minute rate and a twenty-minute example before recording.",
)
@pytest.mark.asyncio
async def test_platform_price_chip_gallery(ui_kit_page, component_doc: ComponentDocRecorder) -> None:
    await ui_kit_page.page.set_viewport_size({"width": 840, "height": 480})
    await ui_kit_page.load("platform-price-chip", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    trigger = root.get_by_role("button")
    await expect(trigger).to_have_attribute("data-mode", "paid")
    await component_doc.step(
        "Стоимость для компании", page=ui_kit_page.page,
        label_en="Company pricing", screenshot_name="recording-rate",
        full_page=False, focus=root,
    )
    await trigger.hover()
    await expect(root.get_by_role("tooltip")).to_be_visible()
    await expect(root.locator(".example b")).to_contain_text("₽")
    await expect(root.locator("article")).to_be_in_viewport(ratio=0.999)
    await expect(root.locator(".example b")).to_be_in_viewport(ratio=1)
    await component_doc.step(
        "Сравните цену записи со стоимостью звонка", page=ui_kit_page.page,
        label_en="Compare recording and call charges", screenshot_name="recording-breakdown", focus=None,
    )
    await ui_kit_page.page.keyboard.press("Escape")
    await expect(trigger).to_have_attribute("aria-expanded", "false")
