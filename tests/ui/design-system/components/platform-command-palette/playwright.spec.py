"""Playwright L2 visual documentation for platform-command-palette."""

from __future__ import annotations

import pytest
from playwright.async_api import expect

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-command-palette",
    variant="default",
    doc_slug="platform-command-palette",
    title="Командная строка (Ctrl+K)",
    description="Нажмите Ctrl+K — и начните печатать, что ищете: документ, клиента или действие. Платформа найдёт и сразу откроет. Самый быстрый способ навигации.",
)
@pytest.mark.asyncio
async def test_platform_command_palette_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-command-palette", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await expect(root.get_by_role("option")).to_have_count(3)
    await component_doc.step(
        "Откройте вариант default",
        page=ui_kit_page.page,
        label_en="Open the default variant",
        screenshot_name="default-visible",
        focus=None,
        details=(
            "Здесь компонент показан так, как он выглядит в приложении. "
            "Посмотрите на его состояние — это то, что увидит пользователь."
        ),
        details_en=(
            "The component is shown exactly as it appears in the application. "
            "Look at its state — this is what the user sees."
        ),
    )
    await root.locator("input").fill("док")
    await expect(root.get_by_role("option")).to_have_text(["Документы"])
    await component_doc.step(
        "Найдите раздел «Документы»",
        page=ui_kit_page.page,
        label_en="Find the Documents section",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
        details=(
            "Снимок фиксирует, как компонент выглядит на самом деле — "
            "по нему удобно проверить, что всё на своих местах."
        ),
        details_en=(
            "The screenshot captures how the component actually looks — "
            "use it to check that everything is in place."
        ),
    )
