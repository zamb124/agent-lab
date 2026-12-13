"""Съёмка дизайнерских макет-сцен «ресторан в цифре».

Standalone HTML-сцены в ``mocks/restaurant/*.html`` (file://, без стека)
рендерятся в 1440×900@2x и складываются в ``out/`` → ``land_optimize``
→ ``land/optimized/restaurant-*.png``. Локаль — ``?lang=ru|en``.
"""

from collections.abc import AsyncIterator, Callable, Awaitable
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Page

MOCKS_DIR = Path(__file__).resolve().parent / "mocks" / "restaurant"

SCENES = (
    "model-map",
    "kanban-admin",
    "kitchen-kds",
    "waiter-floor",
    "analytics-dashboard",
    "floor-plan",
    "menu-import",
)

LOCALES = ("ru", "en")


@pytest_asyncio.fixture
async def mock_scene_page(_browser_session: Browser) -> AsyncIterator[Page]:
    """Контекст без auth/proxy — сцены открываются по file://."""
    context = await _browser_session.new_context(
        viewport={"width": 1440, "height": 900},
        device_scale_factor=2,
        reduced_motion="reduce",
    )
    try:
        yield await context.new_page()
    finally:
        await context.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("scene", SCENES)
async def test_restaurant_mock_scene(
    mock_scene_page: Page,
    save_shot: Callable[[Page, str], Awaitable[Path]],
    scene: str,
    locale: str,
) -> None:
    await mock_scene_page.goto(f"{(MOCKS_DIR / f'{scene}.html').as_uri()}?lang={locale}")
    await mock_scene_page.wait_for_timeout(250)
    suffix = "" if locale == "ru" else f"-{locale}"
    await save_shot(mock_scene_page, f"restaurant-{scene}{suffix}")
