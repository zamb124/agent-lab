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
    description="Ваши покупатели входят в магазин по номеру телефона: ввели номер, получили код в SMS, подтвердили — и всё, без паролей.",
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
        "Откройте вариант default",
        page=ui_kit_page.page,
        label_en="Open the default variant",
        screenshot_name="default-visible",
        focus=None,
        details=(
            "Здесь компонент показан так, как он выглядит в приложении. "
            "Посмотрите на его состояние — это то, что увидит пользователь."
        ),
        details_en=(
            "The component is shown exactly as it appears in the application. "
            "Look at its state — this is what the user sees."
        ),
    )
    await ui_kit_page.load("platform-customer-auth", "dark")
    await ui_kit_page.wait_rendered()
    phone = root.locator('input[type="tel"]')
    await phone.fill("+7 999 123-45-67")
    assert await phone.get_attribute("aria-label")
    assert await root.locator('[role="dialog"]').get_attribute("data-theme") == "dark"
    await component_doc.step(
        "Проверьте номер в тёмной теме",
        page=ui_kit_page.page,
        label_en="Check the number in dark mode",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
        details="Поле остаётся доступным по имени после ввода номера.",
        details_en="The phone field keeps its accessible name after typing.",
    )
