"""Verify the compact week navigator in the shared calendar."""

import pytest
from playwright.async_api import expect

from tests.ui.design_system_doc import ComponentDocRecorder
from tests.ui.harness import AppUI


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-calendar",
    variant="default",
    doc_slug="platform-calendar",
    title="Календарь встреч",
    title_en="Meeting calendar",
    description="Выберите день недели, чтобы увидеть его встречи.",
    description_en="Pick a weekday to see its meetings.",
)
@pytest.mark.asyncio
async def test_calendar_week(sync_ui: AppUI, ui_page_system, component_doc: ComponentDocRecorder) -> None:
    page = ui_page_system
    await page.set_viewport_size({"width": 390, "height": 844})
    ranges = []

    def record_range(request):
        if request.method == "POST" and request.url.endswith("/api/calendar/events/list"):
            ranges.append(request.post_data_json)

    page.on("request", record_range)
    await page.goto(f"{sync_ui.origin}/sync/calls/scheduled", wait_until="domcontentloaded")
    root = page.locator("platform-calendar[meetings-only]")
    await expect(root.locator(".calendar-panel[aria-busy=false]")).to_be_visible(timeout=30_000)
    await expect(root.locator(".strip-day")).to_have_count(7)
    selected = root.locator('.strip-day[aria-pressed="true"]')
    await expect(selected).to_have_count(1)
    await component_doc.step(
        "Календарь встреч", page=page, label_en="Meeting calendar",
        screenshot_name="week", focus=None,
    )
    day = root.locator('.strip-day[aria-pressed="false"]').first
    label = await day.get_attribute("aria-label")
    assert label
    await day.click()
    await expect(selected).to_have_attribute("aria-label", label)
    await component_doc.step(
        "Откройте другой день", page=page, label_en="Select another day",
        screenshot_name="day", full_page=False, focus=root,
    )
    assert len(ranges) == 1 and ranges[0]["scheduled_meetings_only"] is True
    async with page.expect_response("**/api/calendar/events/list") as following:
        await root.locator('.toolbar-right button:has(platform-icon[name="chevron-right"])').click()
    assert (await following.value).ok
    await expect(root.locator(".calendar-panel[aria-busy=false]")).to_be_visible()
    assert len(ranges) == 2 and ranges[1]["start_at"] == ranges[0]["end_at"]
