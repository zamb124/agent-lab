"""Playwright L2 visual documentation for platform-variable-resolve-preview."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-variable-resolve-preview",
    variant="default",
    doc_slug="platform-variable-resolve-preview",
    title="Предпросмотр подстановки",
    title_en="Value preview",
    description="Предпросмотр показывает, какое значение подставится при запуске.",
    description_en="The preview shows the value to be used at run time.",
)
@pytest.mark.asyncio
async def test_platform_variable_resolve_preview_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-variable-resolve-preview", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Предпросмотр подстановки",
        page=ui_kit_page.page,
        label_en="Value preview",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните выражение с результатом",
        page=ui_kit_page.page,
        label_en="Compare the expression and result",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
