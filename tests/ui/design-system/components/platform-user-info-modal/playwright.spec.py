"""Playwright L2 visual documentation for platform-user-info-modal."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-user-info-modal",
    variant="default",
    doc_slug="platform-user-info-modal",
    title="Карточка пользователя",
    title_en="User details",
    description="Карточка участника открывается поверх текущей страницы.",
    description_en="A member’s details open over the current page.",
)
@pytest.mark.asyncio
async def test_platform_user_info_modal_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-user-info-modal", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Карточка пользователя",
        page=ui_kit_page.page,
        label_en="User details",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте данные участника",
        page=ui_kit_page.page,
        label_en="Verify the member details",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
