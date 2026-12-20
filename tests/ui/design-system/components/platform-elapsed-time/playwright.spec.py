"""Elapsed time in a live call."""

import re

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-elapsed-time",
    variant="default",
    doc_slug="platform-elapsed-time",
    title="Длительность звонка",
    title_en="Call duration",
    description="Счётчик показывает время с момента подключения к звонку.",
    description_en="The clock displays the time since joining a call.",
)
@pytest.mark.asyncio
async def test_elapsed_time(ui_kit_page, component_doc: ComponentDocRecorder) -> None:
    await ui_kit_page.load("platform-elapsed-time", "default")
    await ui_kit_page.wait_rendered()
    root = ui_kit_page.root_locator
    assert re.fullmatch(r"00:\d\d", await root.evaluate("el => el.shadowRoot.textContent.trim()"))
    await component_doc.step(
        "Длительность звонка",
        page=ui_kit_page.page,
        label_en="Call duration",
        screenshot_name="start",
        focus=None,
    )
    await root.evaluate("el => { el.startedAt = Date.now() - 3660000 }")
    await ui_kit_page.wait_rendered()
    assert re.fullmatch(r"1:01:\d\d", await root.evaluate("el => el.shadowRoot.textContent.trim()"))
    await component_doc.step(
        "Звонок дольше часа",
        page=ui_kit_page.page,
        label_en="A call lasting over an hour",
        screenshot_name="long-call",
        full_page=False,
        focus=root,
    )
