"""The public gallery never loads private agreements."""

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-agreement-archive",
    variant="default",
    doc_slug="platform-agreement-archive",
    title="Мои документы и заказы",
    title_en="My agreements and orders",
    description="Покажите, где искать принятые условия и подтверждения заказов.",
    description_en="Find the terms and order confirmations in the profile.",
)
@pytest.mark.asyncio
async def test_agreement_history(ui_kit_page, component_doc: ComponentDocRecorder) -> None:
    await ui_kit_page.load("platform-agreement-archive", "default")
    await ui_kit_page.wait_rendered()
    root = ui_kit_page.root_locator
    await component_doc.step(
        "Найдите свои документы в профиле",
        label_en="Find your documents in your profile",
        page=ui_kit_page.page,
        details="Откройте раздел «Мои документы и заказы» под настройками языка.",
        details_en="Open My agreements and orders below the language setting.",
        screenshot_name="history",
        focus=None,
    )
    await root.locator("summary").click()
    await root.locator(".note").wait_for(state="visible")
    assert await root.locator(".entry").count() == 0
    await component_doc.step(
        "Проверьте, есть ли документы",
        label_en="Check for documents",
        page=ui_kit_page.page,
        details="Пока список пуст. Когда вы примете условия, здесь появятся дата, текст и ссылка для скачивания.",
        details_en="The list is empty. Once you accept the terms, you will see the date, text and download link here.",
        screenshot_name="empty",
        full_page=False,
        focus=root,
    )
