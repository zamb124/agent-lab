"""Проверка времени карточки из зоны WebView на реальных движках браузеров."""

import pytest

from core.utils.time import parse_utc_input
from tests.fixtures.chromium import BrowserProfile, Browsers
from tests.ui.e2e.ios_webview import timer_label

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch, pytest.mark.real_taskiq]


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
async def test_timer_label_at_device_zone(engine: BrowserProfile, browsers: Browsers) -> None:
    instants = tuple(map(parse_utc_input, (
        "2026-10-25T00:30:00Z", "2026-10-25T01:30:00Z", "2026-12-20T23:00:00Z",
    )))
    browser = await browsers.get(engine)
    for zone, expected in (
        ("Europe/Berlin", ["02:30", "02:30", "00:00"]),
        ("Asia/Kathmandu", ["06:15", "07:15", "04:45"]),
        ("America/New_York", ["20:30", "21:30", "18:00"]),
        ("UTC", ["00:30", "01:30", "23:00"]),
    ):
        async with await browser.new_context(timezone_id=zone) as context:
            page = await context.new_page()
            labels = [await timer_label(page.evaluate, instant) for instant in instants]
            assert labels == expected, zone
