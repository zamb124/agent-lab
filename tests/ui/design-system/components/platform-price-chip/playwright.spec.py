"""Show the scoped price before the user commits to an action."""

from decimal import Decimal

import pytest
from playwright.async_api import expect

from tests.ui.browser_auth import add_auth_token_cookie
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
async def test_platform_price_chip_gallery(ui_kit_page, component_doc: ComponentDocRecorder, auth_token_system: str) -> None:
    quote_requests = []
    ui_kit_page.page.on("request", lambda r: quote_requests.append(r.url) if r.url.endswith("/frontend/api/billing/quotes") else None)
    async with ui_kit_page.page.expect_response("**/frontend/api/auth/probe"):
        await ui_kit_page.load("platform-price-chip", "default")
    await ui_kit_page.wait_rendered()
    guest = ui_kit_page.root_locator
    await expect(guest.get_by_role("button")).to_have_attribute("data-mode", "restricted")
    await expect(guest.locator(".payer, .example, .primary")).to_have_count(0)
    assert not quote_requests

    await add_auth_token_cookie(ui_kit_page.page.context, auth_token_system)
    await ui_kit_page.page.set_viewport_size({"width": 840, "height": 480})
    async with ui_kit_page.page.expect_response("**/frontend/api/billing/quotes") as captured:
        await ui_kit_page.load("platform-price-chip", "default")
    response = await captured.value
    assert response.ok
    assert len(quote_requests) == 1
    assert "no-store" in response.headers["cache-control"]
    quote = await response.json()
    rate, = (item for item in quote["rates"] if item["key"] == "recording")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    trigger = root.get_by_role("button")
    assert rate["state"] in ("paid", "free")
    await expect(trigger).to_have_attribute("data-mode", rate["state"])
    await component_doc.step(
        "Стоимость для компании", page=ui_kit_page.page,
        label_en="Company pricing", screenshot_name="recording-rate",
        full_page=False, focus=root,
    )
    await trigger.hover()
    await expect(root.get_by_role("tooltip")).to_be_visible()
    await expect(root.locator(".payer")).to_contain_text(quote["company_name"])
    await expect(root.locator(".example b")).to_contain_text("₽")
    for selector, key in ((".primary b", "amount"), (".example b", "example_total")):
        shown = await root.locator(selector).inner_text()
        assert Decimal("".join(shown.split()).removesuffix("₽").replace(",", ".")) == Decimal(rate[key])
    await expect(root.locator("article")).to_be_in_viewport(ratio=0.999)
    await expect(root.locator(".example b")).to_be_in_viewport(ratio=1)
    await component_doc.step(
        "Сравните цену записи со стоимостью звонка", page=ui_kit_page.page,
        label_en="Compare recording and call charges", screenshot_name="recording-breakdown", focus=None,
    )
    await ui_kit_page.page.keyboard.press("Escape")
    await expect(trigger).to_have_attribute("aria-expanded", "false")
