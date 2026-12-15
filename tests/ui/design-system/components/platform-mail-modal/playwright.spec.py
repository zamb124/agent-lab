"""Playwright L2 visual documentation for platform-mail-modal."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-mail-modal",
    variant="default",
    doc_slug="platform-mail-modal",
    title="Окно почты",
    title_en="Mailbox",
    description="В почтовом окне можно выбрать письмо и прочитать его.",
    description_en="Select and read a message in the mail window.",
)
@pytest.mark.asyncio
async def test_platform_mail_modal_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-mail-modal", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Окно почты",
        page=ui_kit_page.page,
        label_en="Mailbox",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите письмо по теме",
        page=ui_kit_page.page,
        label_en="Locate a message by subject",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
