"""Страница «Источники» — observability-хаб импорта + карточка админа на карте.

Продовый путь: Chromium + auth-cookie владельца компании, SPA geo на
:9028. Данные — живые geo_sources/geo_regions/geo_stats/geo_source_cursors
стека; CRUD региона и постановка импорта идут боевым контрактом
(WS→op→PostGIS/Redis-стрим geo).

Покрытие: карточки конвейера/источников/курсоров/обогащения/статистики/
регионов, запуск импорта конкретного источника, модалка редактора региона
(create → edit → remove), админ-действие «закрыть дорогу» из карточки
фичи на map-lab.
"""

from __future__ import annotations

import asyncio
import time
from typing import cast

import pytest
from playwright.async_api import Page, expect

from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.harness import AppUI, ui_form_submit, ui_set_platform_field, ui_wait_ws_open
from tests.ui.scenario_doc import ScenarioRecorder

_GEO_UI = AppUI(SERVICE_UI_REGISTRY["geo"])


async def _open_sources(page: Page) -> None:
    _ = await page.goto(f"{_GEO_UI.spa_url()}sources", wait_until="load")
    await expect(page.locator("geo-app")).to_be_visible(timeout=30_000)
    await expect(page.locator("geo-sources-page")).to_be_visible(timeout=30_000)
    await ui_wait_ws_open(page)


async def _open_map_lab(page: Page) -> None:
    _ = await page.goto(f"{_GEO_UI.spa_url()}map-lab", wait_until="load")
    await expect(page.locator("geo-app")).to_be_visible(timeout=30_000)
    await expect(page.locator("geo-map-lab-page")).to_be_visible(timeout=30_000)
    await ui_wait_ws_open(page)


@pytest.mark.scenario(
    service="geo",
    tag="sources",
    doc_slug="admin-sources-hub",
    timeout_seconds=90,
    title="Geo: хаб источников и регионов",
    description=(
        "**Для чего:** Найдите источники геоданных и проверьте состояние загрузки.\n\n"
        "**Какие проблемы решает:** администратор видит состояние конвейера, может запустить источник "
        "и поддерживать актуальный список регионов.\n\n"
        "**Результат:** источник запущен, а тестовый регион создан, изменён и удалён из списка."
    ),
    title_en="Geo: sources and regions hub",
    description_en=(
        "**Purpose:** Find geographic data sources and check their import status.\n\n"
        "**Problems solved:** an administrator can see pipeline health, run a source, and keep the "
        "region list current.\n\n"
        "**Result:** the source is started and a test region is created, edited, and removed from the "
        "list."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_sources_hub_and_region_crud(
    scenario: ScenarioRecorder,
    ui_page_system: Page,
) -> None:
    page = ui_page_system
    _ = await page.add_init_script(
        "localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');"
    )
    await _open_sources(page)
    cards = page.locator("geo-sources-page .card")
    await expect(cards).to_have_count(6, timeout=20_000)
    await scenario.step(
        "Хаб источников: конвейер, источники, курсоры, обогащение, "
        + "статистика и регионы",
        page,
        screenshot_name="sources-hub",
        label_en="Sources hub: pipeline, sources, cursors, enrichment, "
        + "stats and regions",
        details=(
            "Откройте раздел «Покрытие». Шесть карточек показывают конвейер, "
            "источники, курсоры, обогащение, статистику и регионы."
        ),
        details_en=(
            "Open «Coverage». Six cards show the pipeline, sources, cursors, "
            "enrichment, statistics, and regions."
        ),
        focus=None,
    )

    # Запуск импорта конкретного источника — кнопка у «osm» ставит тик.
    sources_card = page.locator("geo-sources-page .card").nth(1)
    osm_row = sources_card.locator("tbody tr", has_text="osm")
    await expect(osm_row).to_be_visible(timeout=15_000)
    await osm_row.locator("platform-button").click()
    await expect(
        page.locator("glass-toast").first
    ).to_be_visible(timeout=10_000)

    # CRUD региона: create → виден в таблице → edit → remove.
    add_btn = page.locator("geo-sources-page .card").nth(5).locator(
        "platform-button"
    ).first
    await add_btn.click()
    modal = page.locator("geo-region-editor-modal")
    await expect(modal).to_be_visible(timeout=10_000)
    await scenario.step(
        "Редактор региона: имя, тип, bbox, экстракты",
        page,
        screenshot_name="region-editor",
        wait_for_toasts=True,
        label_en="Region editor: name, kind, bbox, extracts",
        details=(
            "В карточке регионов нажмите добавление. В редакторе задаются имя, "
            "тип и границы области, которую должен охватывать импорт."
        ),
        details_en=(
            "Click add in the regions card. The editor defines the name, type, "
            "and bounds of the area covered by the import."
        ),
        focus=modal,
    )

    fields = modal.locator("platform-field")
    await ui_set_platform_field(fields.nth(0), "e2e-region")
    await ui_set_platform_field(fields.nth(1), "E2E регион")
    await ui_set_platform_field(fields.nth(4), "55.0")
    await ui_set_platform_field(fields.nth(5), "56.0")
    await ui_set_platform_field(fields.nth(6), "37.0")
    await ui_set_platform_field(fields.nth(7), "38.0")
    await ui_form_submit(modal).click()
    await expect(modal).to_be_hidden(timeout=15_000)
    row = page.locator("geo-sources-page tbody tr", has_text="e2e-region")
    await expect(row.first).to_be_visible(timeout=10_000)
    await scenario.step(
        "Регион создан и виден в таблице регионов",
        page,
        screenshot_name="region-created",
        label_en="Region created and listed",
        details=(
            "Заполните обязательные поля и сохраните регион. Новая строка "
            "«e2e-region» появляется в таблице и доступна для редактирования."
        ),
        details_en=(
            "Fill the required fields and save the region. The «e2e-region» row "
            "appears in the table and is available for editing."
        ),
        focus=row.first,
    )

    # Edit: меняем title через модалку.
    await row.first.locator(".icon-btn").first.click()
    await expect(modal).to_be_visible(timeout=10_000)
    await ui_set_platform_field(modal.locator("platform-field").nth(1), "E2E регион 2")
    await ui_form_submit(modal).click()
    await expect(modal).to_be_hidden(timeout=15_000)
    await expect(
        page.locator("geo-sources-page tbody tr", has_text="E2E регион 2")
    ).to_be_visible(timeout=10_000)

    # Remove: platform-confirm-modal → удаление.
    await page.locator(
        "geo-sources-page tbody tr", has_text="E2E регион 2"
    ).first.locator(".icon-btn.danger").click()
    confirm = page.locator("platform-confirm-modal")
    await expect(confirm).to_be_visible(timeout=10_000)
    await confirm.locator(".btn-danger").click()
    await expect(
        page.locator("geo-sources-page tbody tr", has_text="E2E регион 2")
    ).to_have_count(0, timeout=10_000)
    await scenario.step(
        "Регион отредактирован и удалён — список актуален",
        page,
        screenshot_name="region-list-updated",
        wait_for_toasts=True,
        label_en="Region edited and removed — list is up to date",
        details=(
            "**Демонстрация результата.** Измените название региона, сохраните "
            "его, затем удалите через подтверждение. Строка исчезает из таблицы, "
            "поэтому список снова содержит только актуальные регионы.\n\n"
            "**Итог.** Теперь вы умеете контролировать источники и полностью "
            "управлять регионами импорта."
        ),
        details_en=(
            "**Result demonstration.** Change the region title, save it, then "
            "delete it through the confirmation dialog. Its row disappears, so "
            "the list contains only current regions again.\n\n"
            "**Summary.** You can now monitor sources and fully manage import "
            "regions."
        ),
        focus=page.locator("geo-sources-page .card").nth(5),
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
@pytest.mark.usefixtures("geo_directory_ready")
async def test_map_feature_admin_close_road(ui_page_system: Page) -> None:
    """Карточка дороги на map-lab → «Закрыть дорогу» → модалка → override."""
    page = ui_page_system
    _ = await page.add_init_script(
        "localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');"
    )
    await _open_map_lab(page)
    main_map = page.locator("platform-map.main-map")
    await expect(main_map.locator(".pm-wrap.ready canvas").first).to_be_visible(timeout=20_000)
    # К дороге micro.osm: ждём фичи слоя roads и кликаем по ней.
    map_centered = cast(
        bool,
        await main_map.evaluate(
            "(el) => { el.getMap().jumpTo({ center: [37.6173, 55.7503], zoom: 17 }); return true; }"
        ),
    )
    assert map_centered
    deadline = time.monotonic() + 20.0
    count = 0
    while time.monotonic() < deadline:
        count = cast(
            int,
            await main_map.evaluate(
                """(el) => {
                    const s = el.getMap().getSource('pm-src-roads');
                    return s ? s.serialize().data.features.length : 0;
                }""",
            ),
        )
        if count > 0:
            break
        await asyncio.sleep(0.5)
    assert count > 0, "фичи слоя roads не приехали за 20s"

    x, y = cast(
        tuple[float, float],
        await main_map.evaluate(
            """(el) => {
            const m = el.getMap();
            const layers = m.getStyle().layers
                .filter((l) => l.id.startsWith('pm-lyr-roads'))
                .map((l) => l.id);
            const hits = m.queryRenderedFeatures(undefined, { layers });
            const c = hits[0].geometry.coordinates;
            const ll = Array.isArray(c[0]) ? c[Math.floor(c.length / 2)] : c;
            const p = m.project(ll);
            const r = m.getCanvas().getBoundingClientRect();
            return [r.x + p.x, r.y + p.y];
        }""",
        ),
    )
    await page.mouse.click(x, y)
    popup = page.locator(".maplibregl-popup.pm-card-popup")
    await expect(popup).to_be_visible(timeout=10_000)
    close_btn = popup.locator(".pm-card-act[data-pm-action='edge-close']").first
    await expect(close_btn).to_be_visible(timeout=5_000)
    await close_btn.click()

    modal = page.locator("geo-feature-admin-modal")
    await expect(modal).to_be_visible(timeout=10_000)
    chips = modal.locator(".mode-chip")
    await expect(chips).to_have_count(4)
    await ui_form_submit(modal).click()
    await expect(modal).to_be_hidden(timeout=15_000)

    # Override применён: в аудите страницы «Адреса» появилась запись edge.
    _ = await page.goto(f"{_GEO_UI.spa_url()}addresses", wait_until="load")
    await expect(page.locator("geo-addresses-page")).to_be_visible(timeout=30_000)
    await page.locator("geo-addresses-page .tab").nth(1).click()
    await expect(
        page.locator("geo-addresses-page tbody tr").first
    ).to_be_visible(timeout=15_000)
