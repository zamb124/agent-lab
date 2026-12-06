"""Playwright L2 visual documentation for platform-hover-card."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-hover-card",
    variant="default",
    doc_slug="platform-hover-card",
    title="Карточка при наведении",
    description="Наведите курсор на клиента или сотрудника — всплывёт карточка с ключевой информацией, не нужно никуда переходить.",
)
@pytest.mark.asyncio
async def test_platform_hover_card_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-hover-card", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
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
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте визуальный результат",
        page=ui_kit_page.page,
        label_en="Verify the visual result",
        screenshot_name="default-verified",
        full_page=False,
        # Hover-карточка — floating-ui overlay: позиционируется от вьюпорта внутри
        # вложенного shadow root, осмысленной статичной цели для рамки нет.
        focus=None,
        details=(
            "Снимок фиксирует, как компонент выглядит на самом деле — "
            "по нему удобно проверить, что всё на своих местах."
        ),
        details_en=(
            "The screenshot captures how the component actually looks — "
            "use it to check that everything is in place."
        ),
    )
