"""Playwright L2 visual documentation for platform-agent-plan."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-agent-plan",
    variant="default",
    doc_slug="platform-agent-plan",
    title="План работы агента",
    title_en="Agent plan",
    description="План показывает, что агент уже сделал и над чем работает сейчас.",
    description_en="The plan shows what the agent has finished and what it is working on.",
)
@pytest.mark.asyncio
async def test_platform_agent_plan_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-agent-plan", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "План работы агента",
        page=ui_kit_page.page,
        label_en="Agent plan",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите текущий шаг",
        page=ui_kit_page.page,
        label_en="Locate the active step",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
