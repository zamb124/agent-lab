"""Playwright L2 visual documentation for platform-mail-html-body."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-mail-html-body",
    variant="default",
    doc_slug="platform-mail-html-body",
    title="Письмо в чате",
    title_en="HTML email",
    description="В письме сохраняется форматирование текста и ссылок.",
    description_en="The message displays formatted text and links.",
)
@pytest.mark.asyncio
async def test_platform_mail_html_body_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-mail-html-body", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Письмо в чате",
        page=ui_kit_page.page,
        label_en="HTML email",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте оформление письма",
        page=ui_kit_page.page,
        label_en="Review the message formatting",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
