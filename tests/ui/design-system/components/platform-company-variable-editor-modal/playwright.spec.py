"""Playwright L2 visual documentation for platform-company-variable-editor-modal."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-company-variable-editor-modal",
    variant="default",
    doc_slug="platform-company-variable-editor-modal",
    title="Company Variable Editor Modal",
    description="Visual demonstration of platform-company-variable-editor-modal variant default in the UI Kit playground.",
)
@pytest.mark.asyncio
async def test_platform_company_variable_editor_modal_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-company-variable-editor-modal", "default")
    root = ui_kit_page.root_locator
    await root.wait_for(state="visible", timeout=15_000)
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
    await root.wait_for(state="visible", timeout=15_000)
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
