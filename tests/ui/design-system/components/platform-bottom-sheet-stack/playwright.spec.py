"""Playwright L2 visual documentation for platform-bottom-sheet-stack."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-bottom-sheet-stack",
    variant="default",
    doc_slug="platform-bottom-sheet-stack",
    title="Стек нижних шторок",
    description="Когда из одной шторки открывается вторая, они выстраиваются стопкой: можно вернуться назад шаг за шагом, ничего не потеряв.",
)
@pytest.mark.asyncio
async def test_platform_bottom_sheet_stack_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-bottom-sheet-stack", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Откройте вариант default",
        page=ui_kit_page.page,
        label_en="Open the default variant",
        screenshot_name="default-visible",
        focus=None,
        details=(
            "Playground загружает свойства варианта из manifest.yaml. "
            "Проверьте компоновку и видимое состояние компонента."
        ),
        details_en=(
            "The playground loads the variant properties from manifest.yaml. "
            "Check the component layout and visible state."
        ),
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте визуальный результат",
        page=ui_kit_page.page,
        label_en="Verify the visual result",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
        details=(
            "Корень компонента остаётся видимым после рендера. "
            "Снимок фиксирует документированное состояние для визуальной проверки."
        ),
        details_en=(
            "The component root remains visible after rendering. "
            "The screenshot records the documented state for visual review."
        ),
    )
