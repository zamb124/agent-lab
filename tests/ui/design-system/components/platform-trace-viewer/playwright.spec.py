"""Playwright L2 visual documentation for platform-trace-viewer."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-trace-viewer",
    variant="default",
    doc_slug="platform-trace-viewer",
    title="Цепочка операций",
    title_en="Request trace",
    description="Трассировка показывает порядок операций и их длительность.",
    description_en="A trace shows the order and duration of operations.",
)
@pytest.mark.asyncio
async def test_platform_trace_viewer_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-trace-viewer", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Цепочка операций",
        page=ui_kit_page.page,
        label_en="Request trace",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните время выполнения операций",
        page=ui_kit_page.page,
        label_en="Compare operation durations",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
