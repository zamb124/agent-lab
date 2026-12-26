from collections.abc import AsyncIterator
from pathlib import Path
from struct import unpack

import pytest
import pytest_asyncio
from playwright.async_api import Page

from tests.fixtures.chromium import Browsers
from tests.ui.scenario_doc import ScenarioRecorder, hide_focus_overlay, show_focus_overlay


@pytest_asyncio.fixture
async def page(browsers: Browsers) -> AsyncIterator[Page]:
    async with browsers.local_page("mobile") as instance:
        yield instance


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
@pytest.mark.parametrize("position", ["right: 0", "left: 0", "left: 0; width: 100vw"])
async def test_step_number_does_not_cover_short_labels(page: Page, position: str) -> None:
    await page.set_content(f'<span style="position:fixed;top:8px;{position}">Оценка 0,875</span>')
    label = page.get_by_text("Оценка 0,875")
    await show_focus_overlay(page, label, 12)
    text = await label.bounding_box()
    badge = await page.locator("#platform-scenario-focus-overlay span").bounding_box()
    assert text and badge
    assert 0 <= badge["x"] <= 390 - badge["width"]
    assert 0 <= badge["y"] <= 844 - badge["height"]
    assert (
        badge["x"] + badge["width"] <= text["x"]
        or badge["x"] >= text["x"] + text["width"]
        or badge["y"] >= text["y"] + text["height"]
    )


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
async def test_focus_scrolls_target_and_keeps_hidpi_viewport(browsers: Browsers) -> None:
    async with browsers.local_page("mobile", scale=2) as page:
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
