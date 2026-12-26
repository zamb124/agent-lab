"""Фикстуры маркетинговых скриншотов.

Браузерный контекст с ``device_scale_factor=2`` (PNG ~2880px по ширине),
auth-cookie владельца worker-компании и сиднутый демо-контент всех сервисов.
Кадры пишутся в ``tests/ui/shots/out/<name>.png`` — отсюда их забирает
``scripts/tools/land_optimize.py`` в ``apps/frontend/ui/assets/images/land``.
"""

from __future__ import annotations

import os
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
import pytest_asyncio
from playwright.async_api import Page, expect

from tests.fixtures.llm_runtime import SeedMockLLM
from tests.ui.e2e_worker import bind_ui_scope, ui_e2e_company_id
from tests.ui.pages import Pages
from tests.ui.shots import seed_content

SHOTS_OUT_DIR = Path(os.environ["TEST_RUN_DIR"]) / "shots" if "TEST_RUN_DIR" in os.environ else Path(__file__).resolve().parent / "out"

PAGE_SETTLE_MS = 1200


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if item.path.is_relative_to(Path(__file__).resolve().parent):
            item.add_marker(pytest.mark.shots)


@pytest_asyncio.fixture
async def shot_desktop_page(pages: Pages, auth_token_system: str) -> Page:
    return await pages.shot(auth_token_system)


@pytest_asyncio.fixture
async def shot_mobile_page(pages: Pages, auth_token_system: str) -> Page:
    return await pages.shot(auth_token_system, frame="mobile")


@pytest_asyncio.fixture
async def shot_anonymous_page(pages: Pages) -> Page:
    return await pages.shot()


@pytest_asyncio.fixture
async def shot_anonymous_motion(pages: Pages) -> Page:
    return await pages.shot(motion=True)


@pytest_asyncio.fixture
async def shot_anonymous_mobile(pages: Pages) -> Page:
    return await pages.shot(frame="mobile")


@pytest_asyncio.fixture
async def shot_desktop_companion(
    mock_llm_redis: SeedMockLLM,
    pages: Pages,
    auth_token_system: str,
    frontend_ui,
    tmp_path: Path,
):
    """Настоящее окно companion в shot-кадре 1512×860@2x против живого core.

    Отличается от desktop E2E только геометрией и художественным контекстом:
    IPC, login, ядро и platform-flow-ui остаются настоящими.
    """
    from tests.ui.desktop.harness import desktop_bridge

    page = await pages.shot(auth_token_system, frame="companion")
    async with desktop_bridge(
        page, tmp_path, frontend_ui.origin, mock_llm_redis, device_name=f"Linnex Desktop · {tmp_path.name}",
    ) as bridge:
        yield bridge


@pytest.fixture
def save_shot() -> Callable[[Page, str], Awaitable[Path]]:
    async def _save(page: Page, name: str) -> Path:
        SHOTS_OUT_DIR.mkdir(parents=True, exist_ok=True)
        path = SHOTS_OUT_DIR / f"{name}.png"
        await page.screenshot(path=str(path), full_page=False)
        return path

    return _save


@pytest.fixture
def save_blog_shot() -> Callable[[Page, str, str], Awaitable[Path]]:
    """Кадр статьи блога: ``out/blog/<slug>/<frame>.png`` — вход ``blog_shots_optimize``.

    Подкаталог на статью отделяет кадры блога от плоских маркетинговых shot'ов
    лендинга: оптимизатор раскладывает их в ``assets/images/blog/<slug>/``.
    """

    async def _save(page: Page, slug: str, frame: str) -> Path:
        out_dir = SHOTS_OUT_DIR / "blog" / slug
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{frame}.png"
        await page.screenshot(path=str(path), full_page=False)
        return path

    return _save


async def settle_page(page: Page, ms: int = PAGE_SETTLE_MS) -> None:
    """Дать фабрикам и запросам дорендерить кадр."""
    try:
        await page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass
    await page.evaluate(
        """
        () => {
            const timeout = new Promise((resolve) => setTimeout(resolve, 4000));
            const decodes = Array.from(document.images)
                .filter((img) => !img.complete)
                .slice(0, 60)
                .map((img) => img.decode().catch(() => undefined));
            return Promise.race([Promise.all(decodes), timeout]);
        }
        """
    )
    await page.wait_for_timeout(ms)


# micro.osm: Тверская 1 — центральная точка фикстуры.
GEO_FIXTURE_CENTER = (37.6173, 55.7501)


async def wait_geo_map_ready(
    page: Page,
    *,
    center: tuple[float, float] = GEO_FIXTURE_CENTER,
    zoom: float = 16.5,
    sources: dict[str, int] | None = None,
    timeout_s: float = 45.0,
    nth: int = 0,
) -> None:
    """platform-map: камера на micro.osm и векторная подложка до idle."""
    el = page.locator("platform-map").nth(nth)
    await expect(el).to_be_visible(timeout=30_000)
    await expect(
        page.locator("canvas.maplibregl-canvas").nth(nth)
    ).to_be_visible(timeout=30_000)
    await el.evaluate(
        "(el, c) => el.getMap().jumpTo({ center: c.center, zoom: c.zoom })",
        {"center": [center[0], center[1]], "zoom": zoom},
    )
    deadline = time.monotonic() + timeout_s
    while True:
        ready = await el.evaluate(
            "(el) => { const m = el.getMap(); return m.loaded() && m.areTilesLoaded(); }"
        )
        if ready is True:
            break
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"platform-map не дорендерил подложку за {timeout_s}s"
            )
        await page.wait_for_timeout(300)
    for source, minimum in (sources or {}).items():
        await _wait_geo_source_features(page, source, minimum, nth=nth)


async def _wait_geo_source_features(
    page: Page, source: str, minimum: int, *, nth: int = 0, timeout_s: float = 20.0
) -> None:
    """Фичи geojson-source: поллинг, headless rAF ненадёжен."""
    deadline = time.monotonic() + timeout_s
    count = 0
    while True:
        count = await page.locator("platform-map").nth(nth).evaluate(
            """(el, src) => {
                const s = el.getMap().getSource(src);
                const data = s ? s.serialize().data : null;
                if (!data) return -1;
                if (data.type === 'Feature') return 1;
                return data.features ? data.features.length : 0;
            }""",
            source,
        )
        if count >= minimum:
            return
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"geo source {source}: {count} фич < {minimum} за {timeout_s}s"
            )
        await page.wait_for_timeout(400)


async def click_geo_map_at(
    page: Page, lng_lat: tuple[float, float], *, nth: int = 0
) -> None:
    """Клик по карте в lngLat-точке через project → реальные координаты canvas."""
    pt = await page.locator("platform-map").nth(nth).evaluate(
        "(el, ll) => { const p = el.getMap().project(ll); return {x: p.x, y: p.y}; }",
        [lng_lat[0], lng_lat[1]],
    )
    box = await page.locator("canvas.maplibregl-canvas").nth(nth).bounding_box()
    if box is None:
        raise AssertionError("maplibre canvas без bounding box")
    await page.mouse.click(box["x"] + float(pt["x"]), box["y"] + float(pt["y"]))


# Seed once per service and worker company. Session fixtures run before
# the per-test scope, so their requests need a separate routing identity.
@pytest_asyncio.fixture(scope="session")
async def shot_shops(
    _ui_e2e_company_resources: None, auth_token_system: str, shop_di, shop_worker, geo_directory_ready,
) -> dict[str, dict[str, str]]:
    with bind_ui_scope():
        return await seed_content.seed_demo_shops(
            shop_di, company_id=ui_e2e_company_id(), token=auth_token_system,
        )


@pytest_asyncio.fixture(scope="session")
async def shot_networkle(
    _ui_e2e_company_resources: None, auth_token_system: str,
) -> dict[str, object]:
    with bind_ui_scope():
        return await seed_content.seed_networkle(auth_token_system)


@pytest_asyncio.fixture(scope="session")
async def shot_sync(
    _ui_e2e_company_resources: None, auth_token_system: str, auth_token_system_user2: str,
) -> dict[str, object]:
    with bind_ui_scope():
        return await seed_content.seed_sync(auth_token_system, auth_token_system_user2)


@pytest_asyncio.fixture(scope="session")
async def shot_worktracker(
    _ui_e2e_company_resources: None, auth_token_system: str,
) -> dict[str, object]:
    with bind_ui_scope():
        return await seed_content.seed_worktracker(auth_token_system)


@pytest_asyncio.fixture(scope="session")
async def shot_wiki(
    _ui_e2e_company_resources: None, auth_token_system: str,
) -> dict[str, object]:
    with bind_ui_scope():
        return await seed_content.seed_wiki(auth_token_system)


@pytest_asyncio.fixture(scope="session")
async def shot_office(
    _ui_e2e_company_resources: None, auth_token_system: str,
) -> dict[str, object]:
    with bind_ui_scope():
        return await seed_content.seed_office(auth_token_system)


@pytest_asyncio.fixture(scope="session")
async def shot_flows(
    _ui_e2e_company_resources: None, auth_token_system: str,
) -> dict[str, object]:
    with bind_ui_scope():
        return await seed_content.seed_flows(auth_token_system)


@pytest_asyncio.fixture(scope="session")
async def shot_rag(
    _ui_e2e_company_resources: None, auth_token_system: str,
) -> dict[str, object]:
    with bind_ui_scope():
        return await seed_content.seed_rag(auth_token_system)


@pytest_asyncio.fixture(scope="session")
async def shot_stock(
    _ui_e2e_company_resources: None, auth_token_system: str, stock_di,
) -> dict[str, object]:
    with bind_ui_scope():
        return await seed_content.seed_stock(auth_token_system, stock_di)


async def open_shot(page: Page, url: str, *, settle_ms: int = 1500) -> None:
    await page.goto(url, wait_until="domcontentloaded")
    await settle_page(page, settle_ms)
    await page.evaluate("window.scrollTo(0, 0)")
