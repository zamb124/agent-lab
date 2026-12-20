"""Показ публичной формы без отправки запроса."""

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-account-deletion",
    variant="default",
    doc_slug="platform-account-deletion",
    title="Запрос на удаление аккаунта",
    title_en="Account deletion request",
    description="Откройте форму и проверьте, какой адрес понадобится для подтверждения.",
    description_en="Open the form and check which address you need for verification.",
)
@pytest.mark.asyncio
async def test_account_deletion_details(ui_kit_page, component_doc: ComponentDocRecorder) -> None:
    await ui_kit_page.load("platform-account-deletion", "default")
    await ui_kit_page.wait_rendered()
    root = ui_kit_page.root_locator
    await component_doc.step(
        "Найдите раздел удаления аккаунта",
        label_en="Find the account deletion section",
        page=ui_kit_page.page,
        details="В профиле или на странице поддержки откройте «Удалить аккаунт». Можно прочитать условия, не отправляя запрос.",
        details_en="Open “Delete account” on the support page or in your profile. You can review the terms before submitting a request.",
        screenshot_name="request-section",
        focus=None,
    )
    await root.locator("summary").click()
    await root.locator("form").wait_for(state="visible")
    assert await root.locator("platform-field").count() == 2
    await component_doc.step(
        "Проверьте адрес и условия подтверждения",
        label_en="Review the email field and confirmation terms",
        page=ui_kit_page.page,
        details="Укажите почту аккаунта. Чтобы подать заявку, подтвердите выбор и нажмите «Отправить запрос». Поддержка свяжется с вами по почте для проверки.",
        details_en="Enter your account email. To apply, confirm your choice and select “Send request”. Support will email you to verify ownership.",
        screenshot_name="request-details",
        full_page=False,
        focus=root,
    )
