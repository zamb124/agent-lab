"""Playwright L2 visual documentation for platform-field."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field",
    variant="default",
    doc_slug="platform-field",
    title="Поле ввода",
    description="Все поля форм в платформе единообразны: понятная подпись, подсказка внутри, сообщение об ошибке — формы просто не ошибиться.",
)
@pytest.mark.asyncio
async def test_platform_field_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-field", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    control = root.locator("input")
    await control.fill("Linnex")
    assert await control.input_value() == "Linnex"
    assert await root.get_by_text("Name", exact=True).is_visible()
    await component_doc.step(
        "Введите название",
        page=ui_kit_page.page,
        label_en="Enter a name",
        screenshot_name="default-visible",
        focus=None,
        details="При вводе подпись остаётся видимой над значением. Рамка показывает фокус.",
        details_en="The label stays visible above the typed value. The outline indicates focus.",
    )
    await ui_kit_page.load("platform-field", "error")
    await ui_kit_page.wait_rendered()
    root = ui_kit_page.root_locator
    assert await root.get_by_role("alert").inner_text() == "Check the address"
    await component_doc.step(
        "Проверьте подсказку об ошибке",
        page=ui_kit_page.page,
        label_en="Read the validation message",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
        details="Под полем отображается причина ошибки. Сообщение доступно программе экранного доступа.",
        details_en="The reason appears below the field and is available to screen readers.",
    )
