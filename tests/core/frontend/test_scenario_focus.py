from collections.abc import AsyncIterator
from pathlib import Path
from struct import unpack

import pytest
import pytest_asyncio
from playwright.async_api import Browser, Page, async_playwright

from tests.ui.scenario_doc import ScenarioRecorder, hide_focus_overlay, show_focus_overlay


@pytest_asyncio.fixture(scope="module")
async def browser() -> AsyncIterator[Browser]:
    async with async_playwright() as playwright:
        instance = await playwright.chromium.launch(headless=True, channel="chromium")
        yield instance
        await instance.close()


@pytest_asyncio.fixture
async def page(browser: Browser) -> AsyncIterator[Page]:
    context = await browser.new_context(viewport={"width": 390, "height": 844})
    instance = await context.new_page()
    yield instance
    await context.close()


@pytest.mark.asyncio
async def test_focus_requires_exactly_one_match(page: Page) -> None:
    await page.set_content("<button>Первый</button><button>Второй</button>")

    with pytest.raises(ValueError, match="ровно один элемент, найдено 2"):
        await show_focus_overlay(page, page.locator("button"), 1)

    with pytest.raises(ValueError, match="ровно один элемент, найдено 0"):
        await show_focus_overlay(page, page.locator("a"), 1)


@pytest.mark.asyncio
async def test_focus_requires_visible_element(page: Page) -> None:
    await page.set_content("<button hidden>Скрытая кнопка</button>")

    with pytest.raises(ValueError, match="должен быть видимым"):
        await show_focus_overlay(page, page.locator("button"), 1)


@pytest.mark.asyncio
async def test_focus_marks_shadow_dom_target_inside_mobile_viewport(page: Page) -> None:
    await page.set_content(
        """
        <focus-host></focus-host>
        <script>
          customElements.define('focus-host', class extends HTMLElement {
            connectedCallback() {
              const root = this.attachShadow({ mode: 'open' });
              root.innerHTML = '<button style="position: fixed; inset: 20px 0 auto; width: 100vw; height: 48px">Продолжить</button>';
            }
          });
        </script>
        """
    )

    await show_focus_overlay(page, page.locator("focus-host").get_by_role("button"), 3)

    overlay = page.locator("#platform-scenario-focus-overlay")
    box = await overlay.bounding_box()
    assert box is not None
    assert box["x"] >= 0
    assert box["y"] >= 0
    assert box["x"] + box["width"] <= 390
    assert await overlay.locator("span").text_content() == "3"

    await hide_focus_overlay(page)
    assert await overlay.count() == 0


@pytest.mark.asyncio
async def test_focus_rejects_full_page_capture(page: Page, tmp_path: Path) -> None:
    await page.set_content("<button>Продолжить</button>")
    recorder = ScenarioRecorder(
        title="Фокус",
        description="Проверка фокуса",
        title_en="Focus",
        description_en="Focus check",
        service="frontend",
        tag="testing",
        slug="focus",
        out_dir=tmp_path,
    )

    with pytest.raises(ValueError, match="нельзя сочетать с full_page"):
        await recorder.step(
            "Продолжить",
            page,
            full_page=True,
            label_en="Continue",
            screenshot_name="continue",
            details="Выберите продолжение.",
            details_en="Choose continue.",
            focus=page.get_by_role("button"),
        )


@pytest.mark.asyncio
async def test_focus_scrolls_target_and_keeps_hidpi_viewport(browser: Browser) -> None:
    context = await browser.new_context(
        viewport={"width": 390, "height": 844},
        device_scale_factor=2,
    )
    page = await context.new_page()
    await page.set_content(
        '<div style="height: 1200px"></div><button style="width: 100%">Сохранить</button>'
    )

    button = page.get_by_role("button")
    await show_focus_overlay(page, button, 2)

    button_box = await button.bounding_box()
    assert button_box is not None
    assert 0 <= button_box["y"] < 844
    screenshot = await page.screenshot()
    width, height = unpack(">II", screenshot[16:24])
    assert (width, height) == (780, 1688)

    await hide_focus_overlay(page)
    await context.close()
