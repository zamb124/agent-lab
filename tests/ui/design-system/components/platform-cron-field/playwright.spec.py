"""Playwright L2 visual documentation for platform-cron-field."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-cron-field",
    variant="default",
    doc_slug="platform-cron-field",
    title="Расписание автоматики",
    title_en="Recurring schedule",
    description="Например, расписание `0 9 * * 1` означает запуск по понедельникам в 09:00. Сверьте часовой пояс задания с рабочим временем команды.",
    description_en="For example, `0 9 * * 1` runs every Monday at 09:00. Check the job’s time zone against your team’s working hours.",
)
@pytest.mark.asyncio
async def test_platform_cron_field_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-cron-field", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Расписание автоматики",
        page=ui_kit_page.page,
        label_en="Recurring schedule",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте поля расписания",
        page=ui_kit_page.page,
        label_en="Review the schedule fields",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
