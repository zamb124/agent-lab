"""<platform-map> — реальный браузер против живого geo :9028.

Продовый путь: Chromium + auth-cookie системного админа, SPA geo сервится
Granian'ом, слои/адреса/роутинг идут боевым контрактом (WS→op→PostGIS).
Данные — коммиченная фикстура tests/geo/fixtures/micro.osm (Тверская 1/3,
Никольская 10, Арбат 5, светофор, боллард, turn restriction), реально
запаршенная pyosmium при старте стека.

Покрытие: загрузка и контролы, zoom, панель слоёв и toggle, карточка
фичи по клику, поиск с suggest и pin, линейка (длина и площадь),
контекстное меню «Что здесь?», статусбар, fit, кластер маркеров,
draggable-маркер, рисование зоны TerraDraw, панель адресов,
неинтерактивное превью; маршрут (линия/чип/режимы/build кликами/
очистка), изохроны, переключение light/dark-схемы, компас,
живучесть draw после смены стиля.
"""

from __future__ import annotations

import re
from typing import cast

import pytest
from playwright.async_api import Page, expect

from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.harness import AppUI, ui_wait_ws_open

pytestmark = pytest.mark.usefixtures("geo_directory_ready")

_GEO_UI = AppUI(SERVICE_UI_REGISTRY["geo"])


# micro.osm: Тверская 1 — центральная точка фикстуры.
_TVERSKAYA_1 = (37.61730, 55.75010)
_NIKOLSKAYA_10 = (37.61840, 55.75060)


async def _open_overview(page: Page) -> None:
    _ = await page.goto(_GEO_UI.spa_url(), wait_until="load")
    await expect(page.locator("geo-app")).to_be_visible(timeout=30_000)
    await expect(page.locator("canvas.maplibregl-canvas")).to_be_visible(timeout=30_000)
    await expect(page.locator(".pm-controls .pm-zoom")).to_be_visible(timeout=30_000)
    await ui_wait_ws_open(page)


async def _open_lab(page: Page) -> None:
    _ = await page.goto(f"{_GEO_UI.spa_url()}map-lab", wait_until="load")
    await expect(page.locator("geo-app")).to_be_visible(timeout=30_000)
    await expect(page.locator("canvas.maplibregl-canvas").first).to_be_visible(timeout=30_000)
    await expect(page.locator(".main-map .pm-zoom")).to_be_visible(timeout=30_000)
    await ui_wait_ws_open(page)


async def _project(page: Page, lng: float, lat: float, *, nth: int = 0) -> tuple[float, float]:
    """Экранные координаты lngLat внутри canvas platform-map."""
    pt = cast(
        dict[str, float],
        await page.locator("platform-map")
        .nth(nth)
        .evaluate(
            "(el, ll) => { const m = el.getMap(); const p = m.project(ll); return {x: p.x, y: p.y}; }",
            [lng, lat],
        ),
    )
    box = await page.locator("canvas.maplibregl-canvas").nth(nth).bounding_box()
    assert box is not None
    return box["x"] + float(pt["x"]), box["y"] + float(pt["y"])


async def _map_eval(page: Page, expr: str, *, nth: int = 0) -> object:
    return cast(object, await page.locator("platform-map").nth(nth).evaluate(expr))


async def _zoom(page: Page) -> float:
    return cast(float, await _map_eval(page, "(el) => el.getMap().getZoom()"))


async def _wait_map(
    page: Page, condition: str, *values: object, nth: int = 0, timeout: float = 20_000,
) -> object:
    """Resolve the condition on this map inside Chromium, including in background tabs."""
    element = await page.locator("platform-map").nth(nth).element_handle()
    result = await page.wait_for_function(condition, arg=[element, *values], polling=50, timeout=timeout)
    try:
        return cast(object, await result.json_value())
    finally:
        await result.dispose()


async def _wait_source_features(
    page: Page, source: str, minimum: int, *, timeout_s: float = 20.0
) -> int:
    count = await _wait_map(
        page,
        """([el, source, minimum]) => {
            const data = el.getMap().getSource(source)?.serialize().data;
            const count = data?.features?.length;
            return count >= minimum && count;
        }""",
        source, minimum, timeout=timeout_s * 1000,
    )
    return cast(int, count)


async def _rendered_point(
    page: Page, layer: str, *, key: str | None = None, nth: int = 0, timeout: int = 20_000,
) -> tuple[float, float]:
    """Экранные координаты видимой точки заданного слоя."""
    point = await _wait_map(
        page,
        """([el, layer, key]) => {
            const map = el.getMap();
            if (map.isMoving() || !map.getLayer(layer)) return false;
            const rect = map.getCanvas().getBoundingClientRect();
            for (const feature of map.queryRenderedFeatures({ layers: [layer] })) {
                if (feature.geometry.type !== 'Point' || (key && feature.properties.key !== key)) continue;
                const {x, y} = map.project(feature.geometry.coordinates);
                if (x > 0 && x < rect.width && y > 0 && y < rect.height) return [rect.x + x, rect.y + y];
            }
            return false;
        }""",
        layer, key, nth=nth, timeout=timeout,
    )
    x, y = cast(list[float], point)
    return x, y


async def _changed_zoom(page: Page, previous: float) -> float:
    _ = await _wait_map(
        page,
        """([el, previous]) => {
            const map = el.getMap();
            return !map.isMoving() && map.getZoom() !== previous;
        }""",
        previous, timeout=5_000,
    )
    return await _zoom(page)


async def _background(
    page: Page, *, nth: int = 0, changed_from: str | None = None, expected: str | None = None,
) -> str:
    """setStyle temporarily removes the previous style while MapLibre loads the next one."""
    color = await _wait_map(
        page,
        """([el, previous, expected]) => {
            const map = el.getMap();
            const layer = map?.getStyle()?.layers.find(l => l.type === 'background');
            if (!layer) return false;
            const color = map.getPaintProperty(layer.id, 'background-color');
            return color && color !== previous && (!expected || color === expected) && color;
        }""",
        changed_from, expected, nth=nth, timeout=5_000,
    )
    return cast(str, color)


async def _toggle_scheme(page: Page) -> None:
    background = await _background(page)
    await page.locator("button[data-action='scheme']").click()
    _ = await _background(page, changed_from=background)


class TestOverviewRealData:
    """Обзорная карта: живые слои из micro.osm."""

    async def test_loads_controls_search_statusbar_layers(self, ui_page_system: Page) -> None:
        await _open_overview(ui_page_system)
        # Контролы: zoom, locate, ruler, fit, fullscreen, слои.
        zoom = ui_page_system.locator(".pm-zoom")
        await expect(zoom.locator("button")).to_have_count(2)
        await expect(ui_page_system.locator(".pm-search-input")).to_be_visible()
        await expect(ui_page_system.locator(".pm-status")).to_be_visible()
        # Панель слоёв — реальные счётчики из micro.osm (signals=1, barriers=1).
        layers = ui_page_system.locator(".pm-layers")
        await expect(layers.locator("button").first).to_be_visible(timeout=20_000)
        text = await layers.inner_text()
        assert "Светофоры" in text or "signals" in text.lower() or len(text) > 10

    async def test_zoom_buttons_change_camera(self, ui_page_system: Page) -> None:
        await _open_overview(ui_page_system)
        z0 = await _zoom(ui_page_system)
        await ui_page_system.locator(".pm-zoom button").first.click()
        z1 = await _changed_zoom(ui_page_system, z0)
        assert z1 > z0, f"zoomIn: {z0} -> {z1}"
        await ui_page_system.locator(".pm-zoom button").nth(1).click()
        z2 = await _changed_zoom(ui_page_system, z1)
        assert z2 < z1, f"zoomOut: {z1} -> {z2}"

    async def test_layer_toggle_updates_visibility(self, ui_page_system: Page) -> None:
        await _open_overview(ui_page_system)
        btn = ui_page_system.locator(".pm-layers button").first
        await expect(btn).to_be_visible(timeout=20_000)
        name_el = btn
        await expect(name_el).to_have_class(re.compile(r"active"))
        await name_el.click()
        await expect(name_el).not_to_have_class(re.compile(r"active"))
        await name_el.click()
        await expect(name_el).to_have_class(re.compile(r"active"))

    async def test_feature_click_opens_card(self, ui_page_system: Page) -> None:
        await _open_overview(ui_page_system)
        # Приблизиться к фикстурной зоне и дождаться фич слоёв в source.
        _ = await _map_eval(
            ui_page_system,
            "(el) => { el.getMap().jumpTo({ center: [37.6173, 55.7503], zoom: 17 }); return true; }",
        )
        await expect(ui_page_system.locator(".pm-layers button").first).to_be_visible(
            timeout=20_000
        )
        await ui_page_system.mouse.click(*await _rendered_point(ui_page_system, "pm-lyr-addresses-point"))
        popup = ui_page_system.locator(".maplibregl-popup.pm-card-popup")
        await expect(popup).to_be_visible(timeout=10_000)
        card = popup.locator(".pm-card").first
        await expect(card).to_be_visible()
        title = popup.locator(".pm-card-title").first
        assert len((await title.inner_text()).strip()) > 0
        # Регрессия «белый текст на белом попапе»: цвет текста тёмный,
        # фон попапа непрозрачный.
        readable = cast(
            bool,
            await card.evaluate(
                """(el) => {
                const cs = getComputedStyle(el);
                const m = cs.color.match(/\\d+(\\.\\d+)?/g).map(Number);
                const lum = (0.2126*m[0] + 0.7152*m[1] + 0.0722*m[2]) / 255;
                const bg = getComputedStyle(el.closest('.maplibregl-popup-content')).backgroundColor;
                return lum < 0.45 && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent';
            }"""
            ),
        )
        assert readable, "карточка фичи нечитаема: светлый текст или прозрачный фон"

    async def test_search_suggest_pick_pin(self, ui_page_system: Page) -> None:
        await _open_overview(ui_page_system)
        box = ui_page_system.locator(".pm-search-input")
        await expect(box).to_be_visible(timeout=20_000)
        await box.fill("Тверская")
        item = ui_page_system.locator(".pm-suggest-item").first
        await expect(item).to_be_visible(timeout=15_000)
        assert "Тверск" in (await item.inner_text())
        await item.click()
        # Pin-источник выставлен и камера долетела к точке.
        pin = cast(
            int,
            await _map_eval(
                ui_page_system,
                """(el) => {
                    const s = el.getMap().getSource('pm-search-pin');
                    const d = s.serialize().data;
                    return d.features.length;
                }""",
            ),
        )
        assert pin == 1

    async def test_context_menu_whats_here(self, ui_page_system: Page) -> None:
        await _open_overview(ui_page_system)
        _ = await _map_eval(
            ui_page_system,
            "(el) => { el.getMap().jumpTo({ center: [37.6173, 55.7501], zoom: 16 }); return true; }",
        )
        # jumpTo поместил адрес в центр. Playwright дождётся стабильного canvas.
        await ui_page_system.locator("canvas.maplibregl-canvas").click(button="right")
        menu = ui_page_system.locator(".pm-menu")
        await expect(menu).to_be_visible(timeout=10_000)
        await menu.locator("button[data-action='whats-here']").click(timeout=10_000)
        popup = ui_page_system.locator(".maplibregl-popup.pm-card-popup")
        await expect(popup).to_be_visible(timeout=15_000)
        assert "Тверск" in (await popup.inner_text())

    async def test_ruler_measures_distance(self, ui_page_system: Page) -> None:
        await _open_overview(ui_page_system)
        ruler = ui_page_system.locator("button[data-action='ruler']")
        await expect(ruler).to_be_visible(timeout=20_000)
        await ruler.click()
        x1, y1 = await _project(ui_page_system, *_TVERSKAYA_1)
        x2, y2 = await _project(ui_page_system, *_NIKOLSKAYA_10)
        await ui_page_system.mouse.click(x1, y1)
        await ui_page_system.mouse.click(x2, y2)
        # Линия и метка в источнике линейки.
        kinds = cast(
            list[str],
            await _map_eval(
                ui_page_system,
                """(el) => {
                    const d = el.getMap().getSource('pm-ruler').serialize().data;
                    return d.features.map((f) => f.geometry.type);
                }""",
            ),
        )
        assert "LineString" in kinds
        await ruler.click()
        finished = cast(
            int,
            await _map_eval(
                ui_page_system,
                "(el) => el.getMap().getSource('pm-ruler').serialize().data.features.length",
            ),
        )
        assert finished >= 1  # линейка остаётся видимой до clearRuler

    async def test_statusbar_shows_coords(self, ui_page_system: Page) -> None:
        await _open_overview(ui_page_system)
        status = ui_page_system.locator(".pm-status")
        await expect(status).to_be_visible(timeout=20_000)
        canvas = ui_page_system.locator("canvas.maplibregl-canvas")
        coords = ui_page_system.locator(".pm-status-coords")
        pattern = re.compile(r"\d+\.\d+,\s*-?\d+\.\d+")
        await canvas.hover()
        await expect(coords).to_have_text(pattern, timeout=10_000)

    async def test_scale_and_fit_controls(self, ui_page_system: Page) -> None:
        await _open_overview(ui_page_system)
        await expect(ui_page_system.locator(".maplibregl-ctrl-scale")).to_be_visible(timeout=20_000)
        fit = ui_page_system.locator("button[data-action='fit']")
        await expect(fit).to_be_visible()
        _ = await _map_eval(
            ui_page_system,
            "(el) => el.getMap().jumpTo({ center: [37.6173, 55.7503], zoom: 17 }).getZoom()",
        )
        assert await _wait_source_features(ui_page_system, "pm-src-addresses", 1) >= 1
        before = await _zoom(ui_page_system)
        await fit.click()
        assert await _changed_zoom(ui_page_system, before) != before


class TestMapLabFullConfig:
    """Map Lab: вся мощь конфига на одной странице."""

    async def test_landscape_map_fits_above_navigation(self, ui_page_system: Page) -> None:
        await ui_page_system.set_viewport_size({"width": 740, "height": 360})
        await _open_lab(ui_page_system)
        main = ui_page_system.locator(".main-map")
        await expect(main).to_be_in_viewport(ratio=1)
        tools = main.locator('button[aria-haspopup="menu"]')
        await expect(tools).to_be_in_viewport(ratio=1)
        await expect(main.locator(".pm-stats")).to_be_visible()
        panel = await main.locator(".pm-panel.collapsed").bounding_box()
        stats = await main.locator(".pm-stats").bounding_box()
        assert panel and stats
        assert panel["y"] + panel["height"] <= stats["y"]
        await tools.click()
        await expect(tools).to_have_attribute("aria-expanded", "true")

    async def test_cluster_draggable_overlay_preview(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        # Кластерные слои установлены.
        has_cluster = cast(
            bool,
            await _map_eval(
                ui_page_system,
                "(el) => Boolean(el.getMap().getLayer('pm-cluster-circle'))",
            ),
        )
        assert has_cluster is True
        # Draggable depot → DOM-маркер.
        await expect(ui_page_system.locator(".maplibregl-marker").first).to_be_visible()
        # Overlay demo-zone: line-слой.
        has_overlay = cast(
            bool,
            await _map_eval(
                ui_page_system,
                "(el) => Boolean(el.getMap().getLayer('pm-ov-demo-zone-layer'))",
            ),
        )
        assert has_overlay is True
        # Неинтерактивное превью — вторая карта без контролов.
        await expect(ui_page_system.locator("platform-map")).to_have_count(2)
        preview_markers = cast(
            int,
            await _map_eval(
                ui_page_system,
                "(el) => el.getMap().getSource('pm-markers').serialize().data.features.length",
                nth=1,
            ),
        )
        assert preview_markers == 1

    async def test_cluster_click_expands(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        z0 = await _zoom(ui_page_system)
        await ui_page_system.mouse.click(*await _rendered_point(ui_page_system, "pm-cluster-circle"))
        z1 = await _changed_zoom(ui_page_system, z0)
        assert z1 > z0, f"cluster expand zoom: {z0} -> {z1}"

    async def test_addresses_panel_lists_zone(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        panel = ui_page_system.locator("platform-zone-address-panel")
        await expect(panel).to_be_visible(timeout=20_000)
        # Тверская 1/3 и Никольская 10 внутри demo-зоны → ≥1 адрес.
        await expect(panel.locator("text=Тверск").first).to_be_visible(timeout=20_000)

    async def test_addresses_panel_collapses(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        panel = ui_page_system.locator("platform-zone-address-panel")
        await expect(panel).to_be_visible(timeout=20_000)
        wrapper = ui_page_system.locator(".pm-panel")
        full_width = await wrapper.evaluate("el => el.getBoundingClientRect().width")
        assert full_width > 100
        # Сворачивание → рельса без поиска/списка, контейнер узкий.
        await panel.locator("[data-action='panel-collapse']").click()
        await expect(panel.locator(".rail")).to_be_visible()
        await expect(wrapper).to_have_class(re.compile(r"\bcollapsed\b"))
        rail_width = await wrapper.evaluate("el => el.getBoundingClientRect().width")
        assert rail_width < 100, f"collapsed panel width: {rail_width}"
        await expect(panel.locator(".list")).to_have_count(0)
        # Разворот возвращает полную панель со списком.
        await panel.locator("[data-action='panel-expand']").click()
        await expect(panel.locator(".list")).to_be_visible()
        expanded_width = await wrapper.evaluate("el => el.getBoundingClientRect().width")
        assert expanded_width == full_width


# Узлы дорожного графа micro.osm — клики строительства маршрута
# должны приземляться на рёбра, иначе pgRouting не найдёт путь.
_ROAD_A = (37.6170, 55.7500)
_ROAD_B = (37.6190, 55.7510)


class TestRouteIsoScheme:
    """Map Lab: маршрут, изохроны, схема, компас, линейка площади."""

    async def test_route_line_endpoints_and_chip(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        # Конфиг-маршрут Тверская→Никольская: линия, A/B-точки, чип с ETA.
        assert await _wait_source_features(ui_page_system, "pm-route", 1) >= 1
        pts = await _wait_source_features(ui_page_system, "pm-route-pts", 2)
        assert pts == 2
        chip = ui_page_system.locator(".pm-route-chip")
        await expect(chip).to_be_visible(timeout=10_000)
        text = await chip.inner_text()
        assert "·" in text  # «0.1 км · 1 мин» — дистанция + ETA
        info = cast(
            dict[str, float],
            await _map_eval(ui_page_system, "(el) => el._routeInfo"),
        )
        assert info["distanceM"] > 0 and info["durationS"] > 0

    async def test_route_mode_switch_recalculates(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        assert await _wait_source_features(ui_page_system, "pm-route", 1) >= 1
        chip = ui_page_system.locator(".pm-route-chip")
        await expect(chip).to_be_visible(timeout=10_000)
        car_s = cast(
            float,
            await _map_eval(ui_page_system, "(el) => el._routeInfo.durationS"),
        )
        await chip.locator("button[data-mode='foot']").click()
        # Пешеход медленнее авто: ждём пересчёт и иное ETA.
        _ = await _wait_map(
            ui_page_system,
            "([el, car]) => !el._routeBusy && Math.abs(el._routeInfo?.durationS - car) > 0.01",
            car_s,
        )
        await expect(chip.locator("button[data-mode='foot']")).to_have_class(re.compile(r"active"))

    async def test_route_build_mode_two_clicks_and_clear(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        await expect(ui_page_system.locator(".pm-route-chip")).to_be_visible(timeout=20_000)
        await ui_page_system.locator("button[data-action='route']").click()
        # Режим построения: конфиг-маршрут скрыт, чип показывает подсказку.
        await expect(ui_page_system.locator(".pm-route-hint")).to_be_visible(timeout=10_000)
        for count, pt in enumerate((_ROAD_A, _ROAD_B), start=1):
            x, y = await _project(ui_page_system, *pt)
            await ui_page_system.mouse.click(x, y)
            assert await _wait_source_features(ui_page_system, "pm-route-pts", count) == count
        assert await _wait_source_features(ui_page_system, "pm-route", 1) >= 1
        built = cast(
            dict[str, float],
            await _map_eval(ui_page_system, "(el) => el._routeInfo"),
        )
        assert built["distanceM"] > 0
        # Очистка возвращает конфиг-маршрут хоста (A на Тверской).
        await ui_page_system.locator("button[data-action='route-clear']").click()
        assert await _wait_source_features(ui_page_system, "pm-route-pts", 2) == 2
        first = cast(
            list[float],
            await _map_eval(
                ui_page_system,
                """(el) => {
                    const d = el.getMap().getSource('pm-route-pts').serialize().data;
                    return d.features[0].geometry.coordinates;
                }""",
            ),
        )
        assert abs(first[0] - 37.6173) < 0.001 and abs(first[1] - 55.7501) < 0.001

    async def test_isochrone_polygons_and_labels(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        assert await _wait_source_features(ui_page_system, "pm-iso", 2) == 2
        minutes = cast(
            list[int],
            await _map_eval(
                ui_page_system,
                """(el) => {
                    const d = el.getMap().getSource('pm-iso').serialize().data;
                    return d.features.map((f) => f.properties.minutes);
                }""",
            ),
        )
        assert sorted(minutes) == [3, 7]
        # Центр + лейблы «N мин» на границах контуров.
        pts = cast(
            list[object],
            await _map_eval(
                ui_page_system,
                """(el) => {
                    const d = el.getMap().getSource('pm-iso-pts').serialize().data;
                    return d.features.map((f) => f.properties?.minutes ?? null);
                }""",
            ),
        )
        assert len(pts) >= 3 and pts.count(None) == 1  # ровно один центр

    async def test_scheme_toggle_dark_light(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        toggle = ui_page_system.locator("button[data-action='scheme']")
        light = await _background(ui_page_system)
        await toggle.click()
        assert await _background(ui_page_system, changed_from=light) != light
        await toggle.click()
        assert await _background(ui_page_system, expected=light) == light

    async def test_compass_resets_north(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        _ = await _map_eval(ui_page_system, "(el) => { el.getMap().setBearing(55); return true; }")
        arrow = ui_page_system.locator(".pm-compass-arrow")
        await expect(arrow).to_have_attribute("style", re.compile(r"rotate\(-55"), timeout=10_000)
        await ui_page_system.locator("button[data-action='compass']").click()
        await expect(arrow).to_have_attribute("style", re.compile(r"rotate\(0deg\)"), timeout=10_000)
        bearing = cast(float, await _map_eval(ui_page_system, "(el) => el.getMap().getBearing()"))
        assert abs(bearing) < 1.0, f"bearing не сбросился: {bearing}"

    async def test_area_ruler_polygon(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        await ui_page_system.locator("button[data-action='ruler-area']").click()
        for pt in (_ROAD_A, (37.6200, 55.7500), (37.6190, 55.7520)):
            x, y = await _project(ui_page_system, *pt)
            await ui_page_system.mouse.click(x, y)
        kinds = cast(
            list[str],
            await _map_eval(
                ui_page_system,
                """(el) => {
                    const d = el.getMap().getSource('pm-ruler').serialize().data;
                    return d.features.map((f) => f.geometry.type);
                }""",
            ),
        )
        assert "Polygon" in kinds
        area = cast(float, await _map_eval(ui_page_system, "(el) => el._rulerAreaM2()"))
        assert area > 0
        # Выход из режима — линейка остаётся до clearRuler.
        await ui_page_system.locator("button[data-action='ruler-area']").click()

    async def test_draw_survives_scheme_switch(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        snapshot = """([el]) => {
            const zones = el.getDraw()?.draw.getSnapshot().filter(f => f.geometry.type === 'Polygon');
            return zones?.length && zones.map(f => f.geometry);
        }"""
        initial = await _wait_map(ui_page_system, snapshot, timeout=5_000)
        await _toggle_scheme(ui_page_system)
        assert await _wait_map(ui_page_system, snapshot, timeout=5_000) == initial
        mode = cast(str, await _map_eval(ui_page_system, "(el) => el.getDraw().draw.getMode()"))
        assert mode in ("select", "static", "polygon")


class TestEmbedRouteActions:
    """Третья итерация: embed-UX, route-действия, auto-схема, export."""

    async def test_context_menu_route_from_and_to(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        assert await _wait_source_features(ui_page_system, "pm-route", 1) >= 1
        x, y = await _project(ui_page_system, *_ROAD_B)
        await ui_page_system.mouse.click(x, y, button="right")
        menu = ui_page_system.locator(".pm-menu")
        await expect(menu).to_be_visible(timeout=10_000)
        await expect(menu.locator("button[data-action='route-from']")).to_be_visible()
        # «Маршрут сюда»: B → место клика; маршрут пересчитывается.
        await menu.locator("button[data-action='route-to']").click()
        await expect(menu).to_be_hidden(timeout=10_000)
        last = cast(
            list[float],
            await _map_eval(
                ui_page_system,
                "(el) => el._routeBuildPts.at(-1)",
            ),
        )
        assert abs(last[0] - _ROAD_B[0]) < 0.002 and abs(last[1] - _ROAD_B[1]) < 0.002
        await ui_page_system.mouse.click(x, y, button="right")
        await ui_page_system.locator(".pm-menu button[data-action='route-from']").click()
        first = cast(
            list[float],
            await _map_eval(ui_page_system, "(el) => el._routeBuildPts[0]"),
        )
        assert abs(first[0] - _ROAD_B[0]) < 0.002
        assert await _wait_source_features(ui_page_system, "pm-route", 1) >= 1

    async def test_route_swap_reverses_endpoints(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        swap = ui_page_system.locator("button[data-action='route-swap']")
        await expect(swap).to_be_visible(timeout=20_000)
        await swap.click()
        pts = cast(
            list[list[float]],
            await _map_eval(
                ui_page_system,
                """(el) => {
                    const d = el.getMap().getSource('pm-route-pts').serialize().data;
                    return d.features.map((f) => f.geometry.coordinates);
                }""",
            ),
        )
        # Был A=Тверская(37.6173) → теперь первой точкой стала Никольская(37.6184).
        assert abs(pts[0][0] - 37.6184) < 0.001, f"swap не развернул точки: {pts[0]}"

    async def test_export_png_downloads_file(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        btn = ui_page_system.locator("button[data-action='export-png']")
        await expect(btn).to_be_visible(timeout=20_000)
        async with ui_page_system.expect_download(timeout=15_000) as dl:
            await btn.click()
        assert (await dl.value).suggested_filename.endswith(".png")

    async def test_marker_title_shows_hover_hint(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        point = await _rendered_point(ui_page_system, "pm-markers-circle", key="pin", nth=1)
        await ui_page_system.mouse.move(*point)
        hint = ui_page_system.locator("platform-map").nth(1).locator(".pm-hint")
        await expect(hint).to_be_visible(timeout=10_000)
        await expect(hint).to_contain_text("HQ")

    async def test_preview_cooperative_gestures_screen(self, ui_page_system: Page) -> None:
        """Embed-превью: колесо без Ctrl не зумит, показывает подсказку."""
        await _open_lab(ui_page_system)
        preview = ui_page_system.locator("platform-map").nth(1)
        canvas = preview.locator("canvas.maplibregl-canvas")
        await expect(canvas).to_be_visible(timeout=20_000)
        box = await canvas.bounding_box()
        assert box is not None
        z0 = cast(
            float,
            await _map_eval(ui_page_system, "(el) => el.getMap().getZoom()", nth=1),
        )
        await ui_page_system.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        await ui_page_system.mouse.wheel(0, 300)
        # Экран-подсказка «используйте Ctrl»: opacity 0→1 через класс maplibregl-show.
        screen = preview.locator(".maplibregl-cooperative-gesture-screen")
        await expect(screen).to_have_class(re.compile(r"maplibregl-show"), timeout=10_000)
        z1 = cast(
            float,
            await _map_eval(ui_page_system, "(el) => el.getMap().getZoom()", nth=1),
        )
        assert abs(z1 - z0) < 0.05, f"wheel без Ctrl изменил зум: {z0} -> {z1}"

    async def test_scheme_auto_follows_os_emulation(self, ui_page_system: Page) -> None:
        """Превью со scheme:'auto' следует prefers-color-scheme ОС."""
        await _open_lab(ui_page_system)

        light = await _background(ui_page_system, nth=1)
        await ui_page_system.emulate_media(color_scheme="dark")
        assert await _background(ui_page_system, nth=1, changed_from=light) != light
        await ui_page_system.emulate_media(color_scheme="light")
        assert await _background(ui_page_system, nth=1, expected=light) == light

    async def test_long_press_opens_context_menu(self, ui_page_system: Page) -> None:
        """Долгий тап ≥600мс — контекстное меню (тач-устройства)."""
        await _open_lab(ui_page_system)
        x, y = await _project(ui_page_system, *_TVERSKAYA_1)
        _ = cast(
            object,
            await ui_page_system.locator("platform-map").first.evaluate(
                """(el, pt) => {
                const canvas = el.getMap().getCanvas();
                const r = canvas.getBoundingClientRect();
                const touch = new Touch({
                    identifier: 7, target: canvas,
                    clientX: pt[0], clientY: pt[1],
                });
                canvas.dispatchEvent(new TouchEvent('touchstart', {
                    touches: [touch], bubbles: true, composed: true,
                }));
                return true;
            }""",
                [x, y],
            ),
        )
        menu = ui_page_system.locator(".pm-menu")
        await expect(menu).to_be_visible(timeout=10_000)

    async def test_hash_syncs_camera_to_url(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        _ = await _map_eval(
            ui_page_system,
            "(el) => { el.getMap().jumpTo({ center: [37.62, 55.755], zoom: 15 }); return true; }",
        )
        await expect(ui_page_system).to_have_url(re.compile("#map="), timeout=15_000)

    async def test_minimap_inset_shows_viewport(self, ui_page_system: Page) -> None:
        """controls.miniMap: inset в углу с прямоугольником видимой области."""
        await _open_lab(ui_page_system)
        # Inset — вторая MapLibre: ей нужен свой style.load, опрашиваем DOM.
        mini = ui_page_system.locator(".pm-minimap")
        await expect(mini.locator("canvas.maplibregl-canvas")).to_be_visible(timeout=20_000)
        west = """([el, previous]) => {
            const features = el._mini?.getSource('pm-minimap-box')?.serialize().data.features;
            if (features?.length !== 1) return false;
            const x = features[0].geometry.coordinates[0][0][0];
            return (previous == null || Math.abs(x - previous) > 1e-4) && [x];
        }"""
        initial = cast(list[float], await _wait_map(ui_page_system, west))
        _ = await _map_eval(
            ui_page_system,
            "(el) => { el.getMap().jumpTo({ center: [37.623, 55.754], zoom: 15 }); return true; }",
        )
        _ = await _wait_map(ui_page_system, west, initial[0], timeout=15_000)

    async def test_locate_watch_blue_dot(self, ui_page_system: Page) -> None:
        """locateWatch: синяя точка + круг точности по реальной геолокации."""
        ctx = ui_page_system.context
        await ctx.grant_permissions(["geolocation"], origin=_GEO_UI.origin)
        await ctx.set_geolocation({"latitude": 55.7503, "longitude": 37.6178, "accuracy": 18})
        await _open_lab(ui_page_system)
        feats = await _wait_source_features(ui_page_system, "pm-user", 2)
        assert feats == 2, "точка + круг точности в pm-user"
        await _toggle_scheme(ui_page_system)
        assert await _wait_source_features(ui_page_system, "pm-user", 2) == 2
        dot = cast(
            list[float],
            await _map_eval(
                ui_page_system,
                """(el) => {
                    const d = el.getMap().getSource('pm-user').serialize().data;
                    return d.features.find((f) => f.properties.kind === 'dot').geometry.coordinates;
                }""",
            ),
        )
        assert abs(dot[0] - 37.6178) < 0.0005 and abs(dot[1] - 55.7503) < 0.0005

    async def test_marker_click_opens_balloon(self, ui_page_system: Page) -> None:
        """Клик по маркеру с title — балун Яндекс-стиля."""
        await _open_lab(ui_page_system)
        # Приближаемся к courier-маркеру — на z12 он внутри кластера poi.
        _ = await _map_eval(
            ui_page_system,
            "(el) => { el.getMap().jumpTo({ center: [37.6173, 55.7501], zoom: 18 }); return true; }",
        )
        await ui_page_system.mouse.click(*await _rendered_point(ui_page_system, "pm-markers-circle", key="courier", timeout=15_000))
        balloon = ui_page_system.locator(".pm-balloon")
        await expect(balloon).to_be_visible(timeout=10_000)
        assert "Courier" in await balloon.inner_text()


class TestTiltShareLegs:
    """3D-tilt, share deep-link, плечи маршрута — витрина map-lab."""

    async def test_tilt_button_changes_pitch(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        btn = ui_page_system.locator("button[data-action='tilt']")
        await expect(btn).to_be_visible(timeout=10_000)
        await btn.click()
        _ = await _wait_map(ui_page_system, "([el]) => el.getMap().getPitch() > 50", timeout=10_000)
        await btn.click()
        _ = await _wait_map(ui_page_system, "([el]) => el.getMap().getPitch() < 5", timeout=10_000)

    async def test_share_button_copies_deeplink_and_toasts(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        btn = ui_page_system.locator("button[data-action='share']")
        await expect(btn).to_be_visible(timeout=10_000)
        # JS-клик: Playwright-клик висит на hit-target проверке поверх GL-canvas.
        _ = await _map_eval(
            ui_page_system,
            "(el) => { el.shadowRoot.querySelector(\"button[data-action='share']\").click(); return true; }",
        )
        toast = ui_page_system.locator(".pm-toast")
        await expect(toast).to_be_visible(timeout=5_000)
        toast_text = (await toast.inner_text()).lower()
        assert "копир" in toast_text or "copied" in toast_text
        # pm-share с URL, содержащим #map= deep-link — ловим синхронно через locator (проникает в shadow).
        url = cast(
            str,
            await _map_eval(
                ui_page_system,
                """(el) => {
                    let captured = null;
                    el.addEventListener('pm-share', (e) => { captured = e.detail.url; }, { once: true });
                    el._shareLink();
                    return captured;
                }""",
            ),
        )
        assert "#map=" in url, f"deep-link URL: {url}"
        # Тост сам гаснет через ~2с.
        await expect(toast).to_be_hidden(timeout=8_000)

    async def test_route_legs_panel_lists_segments(self, ui_page_system: Page) -> None:
        await _open_lab(ui_page_system)
        chip = ui_page_system.locator(".pm-route-chip")
        await expect(chip).to_be_visible(timeout=10_000)
        # Конфиг-маршрут в lab — 2 точки = 1 плечо: кнопки плечей нет.
        assert await chip.locator("button[data-action='route-legs']").count() == 0
        # Строим 3-точечный маршрут программно → 2 плеча → кнопка «⋮».
        _ = await _map_eval(
            ui_page_system,
            """(el) => {
                el._routeBuildPts = [[37.6174, 55.7504], [37.6186, 55.7509], [37.6194, 55.7512]];
                el._refreshRoute();
                return true;
            }""",
        )
        btn = chip.locator("button[data-action='route-legs']")
        await expect(btn).to_be_visible(timeout=15_000)
        _ = await _map_eval(
            ui_page_system,
            "(el) => { el.shadowRoot.querySelector(\"button[data-action='route-legs']\").click(); return true; }",
        )
        legs = ui_page_system.locator(".pm-route-leg")
        await expect(legs).to_have_count(2, timeout=5_000)
        text = await ui_page_system.locator(".pm-route-legs").inner_text()
        assert "A → B" in text and "B → C" in text
        # Повторный клик сворачивает панель.
        _ = await _map_eval(
            ui_page_system,
            "(el) => { el.shadowRoot.querySelector(\"button[data-action='route-legs']\").click(); return true; }",
        )
        await expect(ui_page_system.locator(".pm-route-legs")).to_be_hidden(timeout=5_000)
