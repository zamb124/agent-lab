"""Playwright L2 visual documentation for platform-metric-card."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-metric-card",
    variant="default",
    doc_slug="platform-metric-card",
    title="Карточка показателя",
    title_en="Metric card",
    description="Карточка выделяет один показатель вместе с его названием.",
    description_en="A card pairs one key value with its label.",
)
@pytest.mark.asyncio
async def test_platform_metric_card_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-metric-card", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Карточка показателя",
        page=ui_kit_page.page,
        label_en="Metric card",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте название показателя",
        page=ui_kit_page.page,
        label_en="Check the metric name",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
