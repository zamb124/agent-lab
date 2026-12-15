"""Playwright L2 visual documentation for platform-user-chip."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-user-chip",
    variant="default",
    doc_slug="platform-user-chip",
    title="Метка пользователя",
    title_en="User label",
    description="Короткая подпись показывает участника в строке или списке.",
    description_en="A compact label identifies a person in a row or list.",
)
@pytest.mark.asyncio
async def test_platform_user_chip_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-user-chip", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Метка пользователя",
        page=ui_kit_page.page,
        label_en="User label",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте подпись участника",
        page=ui_kit_page.page,
        label_en="Check the member label",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
