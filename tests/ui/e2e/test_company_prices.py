"""Billing cards in real member sessions, with independent company catalogs."""

import re
from collections.abc import Awaitable, Callable
from decimal import Decimal
from pathlib import Path

import pytest
from playwright.async_api import Page, expect

from apps.frontend.di import FrontendDi
from core.billing.quotes import BillingQuotes, BillingRate
from core.models.billing_resource_price import BillingResourcePrice
from core.models.identity_models import Company
from tests.fixtures.auth import AccountCompany
from tests.ui.e2e.sync_e2e_helpers import sync_e2e_click_create_channel, sync_e2e_open
from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_member_sees_every_company_rate_and_live_recording_changes(
    frontend_ui: AppUI, frontend_di: FrontendDi, unique_id: str,
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]],
) -> None:
    billing = frontend_di.billing_service
    for index, price in enumerate((0.0531, 0.0873)):
        tenant = f"rates-{index}-{unique_id}"
        account = AccountCompany(
            company_id=tenant, name=tenant, email_domain="test.local", subdomain=tenant, platform_llm=index == 0,
        )
        member = await account.provision(frontend_di, user_id=f"member-{tenant}", name="Member", roles=["member"])
        company = await Company.get(tenant)
        assert company
        try:
            await billing.save_resource_price_catalog(tenant, {
                "livekit": {"egress_composite_minute": price}, "llm": {"*": (0.000123, 0.000785)[index]},
            })
            token = Decimal(str(await billing.get_resource_cost_for_company(company, "llm:*")))
            expected = await billing.get_resource_cost_for_company(company, "livekit:egress_composite_minute")
            page = await ui_authenticated_page_factory(member.token)
            navigation = await page.goto(f"{frontend_ui.company_origin(tenant)}/billing", wait_until="domcontentloaded")
            assert navigation and navigation.ok
            # Use the same origin, session and resolver as the loaded tenant page.
            body = BillingQuotes.model_validate(await page.evaluate("""async () => {
                const response = await fetch('/frontend/api/billing/quotes', {signal: AbortSignal.timeout(10000)});
                if (!response.ok || !response.headers.get('cache-control')?.includes('no-store')) {
                    throw new Error(`Unexpected billing response (${response.status})`);
                }
                return response.json();
            }"""))
            assert body.company_id == tenant and body.user_id == f"member-{tenant}"
            route = "free" if index == 0 else "managed"
            assert body.model_routes["llm_chat"] == route
            rates: dict[str, BillingRate] = {row.key: row for row in body.rates}
            assert len(rates) == len(body.rates)
            example = rates["input"].example_total
            assert example is not None and Decimal(example) == token * 1000
            visible = page.locator("frontend-billing-page .price-grid platform-price-chip")
            await expect(visible.first).to_be_visible(timeout=30_000)
            await expect(visible.first.locator(".payer")).to_contain_text(tenant, timeout=15_000)
            # Every advertised unit must have a matching customer-facing line.
            displayed: set[str] = set()
            for chip in await visible.all():
                await expect(chip.locator(".payer")).to_contain_text(tenant)
                for line in await chip.locator("[data-primary], [data-rate]").all():
                    key = await line.get_attribute("data-primary") or await line.get_attribute("data-rate")
                    assert key and key in rates
                    displayed.add(key)
                    amount = rates[key].amount
                    text = (await line.locator("b").text_content() or "").strip()
                    if amount is None:
                        assert text and "₽" not in text and "price." not in text, (key, text)
                    else:
                        assert "₽" in text, key
                        assert Decimal("".join(text.split()).removesuffix("₽").replace(",", ".")) == Decimal(amount), key
            assert displayed == rates.keys()
            models = visible.locator("button").filter(has_text=re.compile("AI-модели|AI models"))
            await models.hover()
            model_card = visible.locator("article:visible")
            await expect(model_card.locator("[data-chat-default]")).to_have_attribute("data-chat-default", route)
            unit = await model_card.locator('[data-rate="input"] b').inner_text()
            assert Decimal(unit.split("₽")[0].strip().replace(",", ".")) == token
            await page.keyboard.press("Escape")
            recording = visible.locator("button").filter(has_text=re.compile("Запись встречи|Meeting recording"))
            await expect(recording).to_have_attribute("data-mode", "paid", timeout=15_000)
            await recording.hover()
            card = visible.locator("article:visible")
            await expect(card).to_have_count(1)
            await expect(card.locator(".payer")).to_contain_text(tenant)
            text = await card.locator(".primary b").inner_text()
            assert Decimal(text.split("₽")[0].strip().replace(",", ".")) == Decimal(str(expected))
            if index == 0:
                # A system administrator can edit prices outside this browser's session.
                await billing.save_resource_price_catalog(tenant, {"livekit": {"egress_composite_minute": 0.0}})
                await expect(recording).to_have_attribute("data-mode", "free", timeout=45_000)
                await expect(card.locator(".primary b")).to_have_text(re.compile(r"^0\s*₽$"))
            await page.keyboard.press("Escape")
            await expect(recording).to_have_attribute("aria-expanded", "false")
        finally:
            await BillingResourcePrice.replace_catalog(tenant, {})


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_sync_price_inspection_preserves_channel_settings(sync_ui: AppUI, ui_page_system: Page) -> None:
    page = ui_page_system
    await sync_e2e_open(sync_ui, page)
    await sync_e2e_click_create_channel(page)
    modal = page.locator("sync-channel-create-modal")
    await expect(modal).to_be_visible(timeout=15_000)
    for action in ("stt", "speech"):
        selector = f'platform-price-chip[action="{action}"]'
        chip = modal.locator(selector)
        switch = modal.locator(".toggle-row").filter(has=page.locator(selector)).locator("platform-switch button")
        await expect(chip.locator("button")).to_have_attribute(
            "data-mode", re.compile("paid|free|external"), timeout=15_000,
        )
        before = await switch.get_attribute("aria-checked")
        assert before in ("true", "false")
        await chip.locator("button").hover()
        await expect(chip.locator("article")).to_be_visible()
        await expect(chip.locator(".payer")).not_to_be_empty()
        if action == "speech":
            await expect(chip.locator(".line")).to_have_count(1)
        await page.keyboard.press("Escape")
        await expect(chip.locator("button")).to_have_attribute("aria-expanded", "false")
        await expect(switch).to_have_attribute("aria-checked", before)
        await expect(modal).to_be_visible()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(90)
async def test_company_price_cards_fit_billing_page(frontend_ui: AppUI, ui_page_system: Page, tmp_path: Path) -> None:
    page = ui_page_system
    response = await page.goto(f"{frontend_ui.origin}/billing", wait_until="domcontentloaded")
    assert response and response.ok
    grid = page.locator("frontend-billing-page .price-grid")
    await expect(grid.locator(".payer").first).to_be_attached(timeout=30_000)
    buttons = grid.get_by_role("button")
    models = buttons.filter(has_text=re.compile("AI-модели|AI models"))
    for width, height in ((1440, 980), (360, 800)):
        await page.set_viewport_size({"width": width, "height": height})
        await expect(models).to_be_visible()
        for button in await buttons.all():
            box = await button.bounding_box()
            assert box and box["x"] >= 0 and box["x"] + box["width"] <= width + 1
            assert await button.get_attribute("data-mode") not in {"restricted", "loading"}
        await models.click()
        card = grid.locator("article:visible")
        await expect(card).to_have_count(1)
        await expect(card.locator(".payer")).not_to_be_empty()
        await expect(card.locator('[data-rate="input"] b')).to_be_in_viewport(ratio=0.99)
        bounds = await card.bounding_box()
        assert bounds and bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= width + 1
        await expect(card).not_to_contain_text("price.")
        for amount in await card.locator("[data-rate] b").all():
            if "₽" in (await amount.text_content() or ""):
                assert await amount.evaluate("""node => {
                    const range = document.createRange();
                    range.selectNodeContents(node);
                    return range.getClientRects().length === 1 && node.scrollWidth <= node.clientWidth;
                }"""), await amount.text_content()
        _ = await page.screenshot(path=tmp_path / f"company-prices-{width}.png", animations="disabled")
        await page.keyboard.press("Escape")
        await expect(models).to_have_attribute("aria-expanded", "false")
