"""Playwright L2 visual documentation for platform-user."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-user",
    variant="default",
    doc_slug="platform-user",
    title="Блок пользователя",
    title_en="User profile",
    description="Имя и изображение помогают узнать участника команды.",
    description_en="A name and picture identify a team member.",
)
@pytest.mark.asyncio
async def test_platform_user_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-user", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Блок пользователя",
        page=ui_kit_page.page,
        label_en="User profile",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте имя с фотографией",
        page=ui_kit_page.page,
        label_en="Match the name to the picture",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
