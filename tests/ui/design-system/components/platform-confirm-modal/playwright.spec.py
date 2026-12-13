"""Playwright L2 visual documentation for platform-confirm-modal."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-confirm-modal",
    variant="default",
    doc_slug="platform-confirm-modal",
    title="Окно подтверждения",
    description="Перед необратимым действием — удалением или оплатой — платформа всегда спросит «Вы уверены?». Случайно ничего не удалится.",
)
@pytest.mark.asyncio
async def test_platform_confirm_modal_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-confirm-modal", "default")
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
    await ui_kit_page.load("platform-confirm-modal", "prompt")
    await ui_kit_page.wait_rendered()
    address = root.locator("input")
    await address.fill("https://example.org/")
    assert await address.input_value() == "https://example.org/"
    assert await root.evaluate("el => el.inputValue") == "https://example.org/"
    await component_doc.step(
        "Укажите адрес ссылки",
        page=ui_kit_page.page,
        label_en="Enter the link address",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
        details="Адрес можно изменить до подтверждения действия.",
        details_en="Edit the address before confirming.",
    )
