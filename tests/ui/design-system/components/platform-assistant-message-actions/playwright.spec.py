"""Playwright L2 visual documentation for platform-assistant-message-actions."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-assistant-message-actions",
    variant="default",
    doc_slug="platform-assistant-message-actions",
    title="Действия с ответом ассистента",
    title_en="Assistant reply actions",
    description="Под ответом находятся команды для работы с этим сообщением.",
    description_en="Actions below a reply apply to that message.",
)
@pytest.mark.asyncio
async def test_platform_assistant_message_actions_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-assistant-message-actions", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Действия с ответом ассистента",
        page=ui_kit_page.page,
        label_en="Assistant reply actions",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Выберите действие под ответом",
        page=ui_kit_page.page,
        label_en="Choose an action below the reply",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
