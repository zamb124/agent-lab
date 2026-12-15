"""Playwright L2 visual documentation for platform-modal-stack."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-modal-stack",
    variant="default",
    doc_slug="platform-modal-stack",
    title="Стопка окон",
    title_en="Stacked dialogs",
    description="Если открыто несколько окон, действия относятся к верхнему.",
    description_en="When several dialogs are open, actions apply to the top one.",
)
@pytest.mark.asyncio
async def test_platform_modal_stack_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-modal-stack", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Стопка окон",
        page=ui_kit_page.page,
        label_en="Stacked dialogs",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Определите активное окно",
        page=ui_kit_page.page,
        label_en="Identify the active dialog",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
