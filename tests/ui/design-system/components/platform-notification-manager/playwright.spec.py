"""Playwright L2 visual documentation for platform-notification-manager."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-notification-manager",
    variant="default",
    doc_slug="platform-notification-manager",
    title="Колокольчик уведомлений",
    title_en="Notifications",
    description="Уведомления сообщают о событиях и результатах операций.",
    description_en="Notifications report events and action outcomes.",
)
@pytest.mark.asyncio
async def test_platform_notification_manager_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-notification-manager", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Колокольчик уведомлений",
        page=ui_kit_page.page,
        label_en="Notifications",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Прочитайте последнее сообщение",
        page=ui_kit_page.page,
        label_en="Read the latest notification",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
