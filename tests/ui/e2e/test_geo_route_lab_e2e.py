"""Страница «Маршрутная лаборатория» /geo/route-lab.

Продовый путь: Chromium + auth-cookie владельца компании, SPA geo на
:9028, маршрут считается боевым `geo/route/calculate` против графа
micro.osm (PostGIS + pgRouting). Без моков.

Покрытие: чипы режимов car/foot/bike/scooter, постановка точек A/B
кликами по карте, метрики дистанции и времени, пересчёт при смене
режима, сброс точек третьим кликом.
"""

from __future__ import annotations

import asyncio
import time
from typing import cast

import pytest
from playwright.async_api import Page, expect

from apps.geo.models.geo_import_state import GeoImportState, GeoImportStatus
from apps.geo.models.geo_road_edge import GeoRoadEdge
from apps.geo.tasks.task_names import GEO_OSM_SYNC_TICK
from core.tasks import enqueue
from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.harness import AppUI, ui_wait_ws_open
from tests.ui.scenario_doc import ScenarioRecorder

_GEO_UI = AppUI(SERVICE_UI_REGISTRY["geo"])

# micro.osm: две точки на дорожном графе Тверской улицы.
_ROAD_A = (37.6170, 55.7500)
_ROAD_B = (37.6190, 55.7510)


@pytest.fixture(scope="module", autouse=True)
async def _geo_graph_imported(geo_worker: None) -> None:
    """Маршруту нужен живой граф: нет рёбер поколения → боевой тик.

    ``current_generation`` может врать после соседних сьютов, чистящих
    строки поколений — проверяем сами рёбра, а не только указатель.
    """
    _ = geo_worker
    state = await GeoImportState.get_state()
    edges = (
        await GeoRoadEdge.objects.filter(generation=state.current_generation).count()
        if state is not None and state.current_generation > 0
        else 0
    )
    if edges == 0 and state is not None:
        state.current_generation = 0
        state.source_modified_at = None
        state.status = GeoImportStatus.IDLE
        _ = await state.save()
    if state is None or edges == 0:
        _ = await enqueue(GEO_OSM_SYNC_TICK, background_kind="background")
        deadline = time.monotonic() + 120.0
        while time.monotonic() < deadline:
            state = await GeoImportState.get_state()
            if state is None:
                await asyncio.sleep(0.5)
                continue
            if state.status == GeoImportStatus.FAILED:
                pytest.fail(f"geo импорт упал: {state.last_error}", pytrace=False)
            if state.current_generation > 0 and state.status == GeoImportStatus.IDLE:
                return
            await asyncio.sleep(0.5)
        pytest.fail("geo импорт не опубликовал поколение за 120s", pytrace=False)


async def _open_route_lab(page: Page) -> None:
    _ = await page.goto(f"{_GEO_UI.spa_url()}route-lab", wait_until="load")
    await expect(page.locator("geo-app")).to_be_visible(timeout=30_000)
    await expect(page.locator("geo-route-lab-page")).to_be_visible(timeout=30_000)
    await expect(page.locator("canvas.maplibregl-canvas")).to_be_visible(timeout=30_000)
    await ui_wait_ws_open(page)


async def _project(page: Page, lng: float, lat: float) -> tuple[float, float]:
    """Экранные координаты lngLat внутри canvas platform-map."""
    pt = cast(
        dict[str, float],
        await page.locator("platform-map").first.evaluate(
            "(el, ll) => { const m = el.getMap(); const p = m.project(ll); return {x: p.x, y: p.y}; }",
            [lng, lat],
        ),
    )
    box = await page.locator("canvas.maplibregl-canvas").bounding_box()
    assert box is not None
    return box["x"] + float(pt["x"]), box["y"] + float(pt["y"])


@pytest.mark.scenario(
    service="geo",
    tag="route_lab",
    doc_slug="route-lab",
    timeout_seconds=90,
    title="Geo: маршрутная лаборатория",
    description=(
        "**Для чего:** Укажите начальную и конечную точки и постройте маршрут между ними.\n\n"
        "**Какие проблемы решает:** карта рассчитывает дистанцию и время без ручных измерений и "
        "пересчитывает путь для автомобиля или пешехода.\n\n"
        "**Результат:** маршрут A→B построен, а пеший режим показывает обновлённые метрики."
    ),
    title_en="Geo: route lab",
    description_en=(
        "**Purpose:** Set the start and destination and calculate a route between them.\n\n"
        "**Problems solved:** the map calculates distance and duration without manual measurements "
        "and recalculates for driving or walking.\n\n"
        "**Result:** the A→B route is built and walking mode shows updated metrics."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_route_lab_builds_route_and_switches_mode(
    scenario: ScenarioRecorder,
    ui_page_system: Page,
) -> None:
    page = ui_page_system
    _ = await page.add_init_script(
        "localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');"
    )
    await _open_route_lab(page)

    # Чипы режимов: 4 кнопки, car активен по умолчанию.
    modes = page.locator("geo-route-lab-page .map-modes .mode-btn")
    await expect(modes).to_have_count(4)
    await expect(modes.first).to_have_class("mode-btn active")
    # Подсказка ожидания кликов видна, метрик нет.
    await expect(page.locator("geo-route-lab-page .map-hint")).to_be_visible()
    await expect(page.locator("geo-route-lab-page .map-metrics")).to_have_count(0)
    await scenario.step(
        "Откройте маршрутную лабораторию",
        page,
        screenshot_name="route-lab-ready",
        label_en="Open the route lab",
        details=(
            "Откройте раздел «Маршруты». Над картой доступны режимы движения, "
            "а подсказка предлагает поставить начальную и конечную точки."
        ),
        details_en=(
            "Open «Routes». Travel modes are available above the map, and the "
            "hint asks you to place the start and destination."
        ),
        focus=None,
    )

    # Камера на граф micro.osm.
    map_centered = cast(
        bool,
        await page.locator("platform-map").first.evaluate(
            "(el) => { el.getMap().jumpTo({ center: [37.6180, 55.7505], zoom: 16 }); return true; }"
        ),
    )
    assert map_centered
    await asyncio.sleep(0.5)

    # Клик 1 — точка A: маркер ставится, метрик ещё нет.
    x, y = await _project(page, *_ROAD_A)
    await page.mouse.click(x, y)
    await asyncio.sleep(0.3)
    await expect(page.locator("geo-route-lab-page .map-hint")).to_be_visible()
    await scenario.step(
        "Поставьте начальную точку A",
        page,
        screenshot_name="route-start-point",
        label_en="Place start point A",
        details=(
            "Кликните по дороге на карте. Появится точка A, а подсказка предложит "
            "выбрать место назначения."
        ),
        details_en=(
            "Click a road on the map. Point A appears and the hint asks you to "
            "choose the destination."
        ),
        focus=page.locator("platform-map").first,
    )

    # Клик 2 — точка B: боевой route/calculate → метрики.
    x, y = await _project(page, *_ROAD_B)
    await page.mouse.click(x, y)
    metrics = page.locator("geo-route-lab-page .map-metrics")
    await expect(metrics).to_be_visible(timeout=20_000)
    car_text = await metrics.inner_text()
    assert "км" in car_text or "km" in car_text, car_text
    await scenario.step(
        "Маршрут A→B построен: дистанция и время на карте",
        page,
        screenshot_name="route-built",
        label_en="Route A→B built: distance and duration on the map",
        details=(
            "Поставьте точку B вторым кликом. Карта соединит точки, а панель "
            "метрик покажет длину пути и расчётное время."
        ),
        details_en=(
            "Place point B with the second click. The map connects the points "
            "and the metrics panel shows distance and estimated duration."
        ),
        focus=metrics,
    )

    # Смена режима foot → пересчёт, метрики остаются.
    await modes.nth(1).click()
    await expect(modes.nth(1)).to_have_class("mode-btn active")
    await expect(metrics).to_be_visible(timeout=20_000)
    foot_text = await metrics.inner_text()
    assert foot_text, "метрики исчезли после смены режима"
    await scenario.step(
        "Режим «пешком» пересчитал маршрут",
        page,
        screenshot_name="walking-route",
        label_en="Foot mode recalculated the route",
        details=(
            "**Демонстрация результата.** Нажмите режим «Пешком». Активный чип "
            "меняется, а маршрут и метрики остаются на карте с новым расчётом.\n\n"
            "**Итог.** Теперь вы умеете строить маршрут по двум точкам и "
            "сравнивать время для разных способов передвижения."
        ),
        details_en=(
            "**Result demonstration.** Click «Walking». The active chip changes "
            "and the route and metrics remain visible with a new calculation.\n\n"
            "**Summary.** You can now build a two-point route and compare travel "
            "times for different modes."
        ),
        focus=modes.nth(1),
    )

    # Третий клик — сброс: новая точка A, метрики и B убираются.
    x, y = await _project(page, *_ROAD_A)
    await page.mouse.click(x, y)
    await asyncio.sleep(0.3)
    await expect(metrics).to_have_count(0)


@pytest.mark.scenario(
    service="geo",
    tag="route_lab",
    doc_slug="route-lab-matrix",
    timeout_seconds=90,
    title="Geo: матрица времени и оптимальный объезд",
    description=(
        "**Для чего:** Сравните расстояния между несколькими точками в таблице маршрутов.\n\n"
        "**Какие проблемы решает:** инструменты автоматически строят матрицу длительностей и "
        "последовательность остановок для доставки.\n\n"
        "**Результат:** показаны матрица 2×2 и оптимальный порядок двух точек."
    ),
    title_en="Geo: time matrix and optimal order",
    description_en=(
        "**Purpose:** Compare distances between several locations in the route matrix.\n\n"
        "**Problems solved:** the tools automatically build a duration matrix and a delivery stop "
        "sequence.\n\n"
        "**Result:** a 2×2 matrix and an optimal two-point order are displayed."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_route_lab_matrix_and_order(
    scenario: ScenarioRecorder,
    ui_page_system: Page,
) -> None:
    page = ui_page_system
    _ = await page.add_init_script(
        "localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');"
    )
    await _open_route_lab(page)

    map_centered = cast(
        bool,
        await page.locator("platform-map").first.evaluate(
            "(el) => { el.getMap().jumpTo({ center: [37.6180, 55.7505], zoom: 16 }); return true; }"
        ),
    )
    assert map_centered
    await asyncio.sleep(0.5)

    # Инструмент «Матрица»: два клика ставят точки, «Вычислить» — таблица 2×2.
    matrix_tool = page.locator("geo-route-lab-page .map-tools [data-tool='matrix']")
    await matrix_tool.click()
    await scenario.step(
        "Выберите инструмент «Матрица»",
        page,
        screenshot_name="matrix-tool",
        label_en="Select the Matrix tool",
        details=(
            "На панели инструментов выберите «Матрица». Карта перейдёт в режим "
            "добавления точек для сравнения времени пути."
        ),
        details_en=(
            "Select «Matrix» in the toolbar. The map enters point-selection mode "
            "for comparing travel times."
        ),
        focus=matrix_tool,
    )
    for pt in (_ROAD_A, _ROAD_B):
        x, y = await _project(page, *pt)
        await page.mouse.click(x, y)
        await asyncio.sleep(0.3)
    compute = page.locator("geo-route-lab-page .map-actions [data-action='compute']")
    await expect(compute).to_be_visible()
    await scenario.step(
        "Добавьте точки сравнения",
        page,
        screenshot_name="matrix-points",
        label_en="Add comparison points",
        details=(
            "Поставьте на карте две точки. Кнопка вычисления становится доступна, "
            "когда данных достаточно для матрицы."
        ),
        details_en=(
            "Place two points on the map. The compute button becomes available "
            "when there is enough data for the matrix."
        ),
        focus=compute,
    )
    await compute.click()
    panel = page.locator("geo-route-lab-page .map-panel[data-panel='matrix']")
    await expect(panel).to_be_visible(timeout=20_000)
    await expect(panel.locator("tbody tr")).to_have_count(2)
    await scenario.step(
        "Матрица 2×2 длительностей построена боевым движком",
        page,
        screenshot_name="duration-matrix",
        label_en="2×2 duration matrix computed by the real engine",
        details=(
            "Нажмите «Вычислить». В панели появится таблица 2×2 со временем "
            "поездки между каждой парой выбранных точек."
        ),
        details_en=(
            "Click «Compute». A 2×2 table appears with travel time between each "
            "pair of selected points."
        ),
        focus=panel,
    )

    # Инструмент «Объезд»: старт + остановка → оптимальная последовательность.
    await page.locator("geo-route-lab-page .map-tools [data-tool='order']").click()
    for pt in (_ROAD_A, _ROAD_B):
        x, y = await _project(page, *pt)
        await page.mouse.click(x, y)
        await asyncio.sleep(0.3)
    await page.locator("geo-route-lab-page .map-actions [data-action='compute']").click()
    order_panel = page.locator("geo-route-lab-page .map-panel[data-panel='order']")
    await expect(order_panel).to_be_visible(timeout=20_000)
    await expect(order_panel.locator(".seq .pill")).to_have_count(2)
    await scenario.step(
        "Оптимальный объезд: последовательность S → P2 и итог маршрута",
        page,
        screenshot_name="optimal-stop-order",
        label_en="Optimal order: sequence S → P2 with route totals",
        details=(
            "**Демонстрация результата.** Переключитесь на «Объезд», поставьте "
            "старт и остановку и вычислите маршрут. Панель показывает порядок "
            "S → P2 и итоговые показатели.\n\n"
            "**Итог.** Теперь вы умеете сравнивать время между точками и получать "
            "готовую последовательность остановок."
        ),
        details_en=(
            "**Result demonstration.** Switch to «Order», place a start and a "
            "stop, and compute. The panel shows S → P2 and route totals.\n\n"
            "**Summary.** You can now compare travel times and obtain a ready "
            "stop sequence."
        ),
        focus=order_panel,
    )
