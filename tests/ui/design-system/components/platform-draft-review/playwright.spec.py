"""Проверка предложения и отказа в галерее."""

import pytest
from playwright.async_api import expect

from tests.ui.design_system_doc import ComponentDocRecorder, ComponentPreview


@pytest.mark.ui_component(
    service="platform", tag="ui-kit", component="platform-draft-review", variant="default",
    doc_slug="platform-draft-review", title="Изменения в черновике", title_en="Draft review",
    description="Сравните версии перед решением.", description_en="Compare both versions before deciding.",
)
@pytest.mark.asyncio
async def test_platform_draft_review(ui_kit_page: ComponentPreview, component_doc: ComponentDocRecorder) -> None:
    await ui_kit_page.load("platform-draft-review", "default")
    root = ui_kit_page.root_locator
    assert await root.evaluate("""async el => {
        await customElements.whenDefined(el.localName);
        await el.updateComplete;
        void el.present([{label:'FAQ', before:'FAQ', after:'Help'}], new AbortController().signal);
        return el.active;
    }""") is True
    await ui_kit_page.wait_rendered()
    diff = root.locator(".diff")
    await expect(diff).to_contain_text("Help")
    await component_doc.step(
        "Изменения в черновике", page=ui_kit_page.page, label_en="Draft review",
        screenshot_name="comparison", focus=None,
    )
    await root.locator("summary").click()
    await expect(diff).to_be_hidden()
    await component_doc.step(
        "Проверьте выбранное поле", page=ui_kit_page.page, label_en="Check the selected field",
        screenshot_name="field", focus=root, full_page=False,
    )
    await root.locator('[data-action="reject"] button').click()
    await expect(root).to_be_hidden()
