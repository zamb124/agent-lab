"""Playwright L2 visual documentation for platform-customer-auth."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-customer-auth",
    variant="default",
    doc_slug="platform-customer-auth",
    title="Вход покупателя по телефону",
    title_en="Customer sign-in",
    description="Покупатель указывает номер телефона для входа в магазин.",
    description_en="Customers enter their phone number to sign in to the store.",
)
@pytest.mark.asyncio
async def test_platform_customer_auth_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-customer-auth", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Вход покупателя по телефону",
        page=ui_kit_page.page,
        label_en="Customer sign-in",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.load("platform-customer-auth", "dark")
    await ui_kit_page.wait_rendered()
    phone = root.locator('input[type="tel"]')
    await phone.fill("+7 999 123-45-67")
    assert await phone.get_attribute("aria-label")
    assert await root.locator('[role="dialog"]').get_attribute("data-theme") == "dark"
    await component_doc.step(
        "Проверьте формат номера",
        page=ui_kit_page.page,
        label_en="Check the phone number format",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
