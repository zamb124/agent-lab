"""Маркетинговые кадры продуктов на реальном стеке и демо-данных.

Запуск (после `make test-up`):
    UI_E2E_USE_LVH_ME=1 uv run pytest tests/ui/shots -v

PNG пишутся в ``tests/ui/shots/out/``. Каждый кадр вручную проверяется
как маркетинговая картинка перед переносом в ``land/``.
"""

from __future__ import annotations

import time

import pytest
from playwright.async_api import Page, expect

from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.harness import AppUI
from tests.ui.shots.conftest import (
    click_geo_map_at,
    dismiss_cookie_banner,
    settle_page,
    wait_geo_map_ready,
)
from tests.ui.e2e_worker import ui_e2e_company_id
from tests.ui.shots.seed_content import SHOP_HOST_ORIGIN, SHOP_PUBLIC_API, api_origin

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(300)]


def _ui(service_key: str) -> AppUI:
    return AppUI(SERVICE_UI_REGISTRY[service_key])


def _shops(seeded: dict[str, object]) -> dict[str, dict[str, str]]:
    shops = seeded["shops"]
    assert isinstance(shops, dict)
    return shops


async def _goto(page: Page, url: str, *, settle_ms: int = 1500) -> None:
    await page.goto(url, wait_until="domcontentloaded")
    await settle_page(page, settle_ms)
    await page.evaluate("window.scrollTo(0, 0)")


# === Shop: публичная витрина (светлая тема, без auth) ===

CAFE_LIGHT = "?tmode=light&thero=cover"


async def _open_storefront(page: Page, slug: str, query: str = "") -> None:
    await _goto(
        page,
        f"{SHOP_HOST_ORIGIN}{SHOP_PUBLIC_API}/s/{slug}{query}",
        settle_ms=2500,
    )
    await expect(page.locator(".item").first).to_be_visible(timeout=30_000)


async def test_shot_shop_cafe_storefront(
    shot_anonymous_page: Page, marketing_seeded, save_shot
) -> None:
    slug = _shops(marketing_seeded)["cafe"]["slug"]
    await _open_storefront(shot_anonymous_page, slug, CAFE_LIGHT)
    await save_shot(shot_anonymous_page, "shop-cafe-storefront")


async def test_shot_shop_cafe_storefront_grid(
    shot_anonymous_page: Page, marketing_seeded, save_shot
) -> None:
    slug = _shops(marketing_seeded)["cafe"]["slug"]
    await _open_storefront(shot_anonymous_page, slug, CAFE_LIGHT)
    await shot_anonymous_page.evaluate("window.scrollBy(0, 600)")
    await shot_anonymous_page.wait_for_timeout(800)
    await save_shot(shot_anonymous_page, "shop-cafe-grid")


async def test_shot_shop_cafe_product_modal(
    shot_anonymous_page: Page, marketing_seeded, save_shot
) -> None:
    slug = _shops(marketing_seeded)["cafe"]["slug"]
    await _open_storefront(shot_anonymous_page, slug, CAFE_LIGHT)
    first = shot_anonymous_page.locator(".item").first
    await first.click()
    await shot_anonymous_page.wait_for_timeout(1200)
    await save_shot(shot_anonymous_page, "shop-cafe-product")


async def test_shot_shop_cafe_cart(
    shot_anonymous_page: Page, marketing_seeded, save_shot
) -> None:
    slug = _shops(marketing_seeded)["cafe"]["slug"]
    await _open_storefront(shot_anonymous_page, slug, CAFE_LIGHT)
    add = shot_anonymous_page.locator(".item .add").first
    await add.click()
    await shot_anonymous_page.wait_for_timeout(1000)
    await shot_anonymous_page.locator(".item .add").nth(1).click()
    await shot_anonymous_page.wait_for_timeout(1500)
    await save_shot(shot_anonymous_page, "shop-cafe-cart")


async def test_shot_shop_pizza_storefront(
    shot_anonymous_page: Page, marketing_seeded, save_shot
) -> None:
    slug = _shops(marketing_seeded)["pizza"]["slug"]
    await _open_storefront(shot_anonymous_page, slug)
    await save_shot(shot_anonymous_page, "shop-pizza-storefront")


async def test_shot_shop_market_storefront(
    shot_anonymous_page: Page, marketing_seeded, save_shot
) -> None:
    slug = _shops(marketing_seeded)["market"]["slug"]
    await _open_storefront(shot_anonymous_page, slug)
    await save_shot(shot_anonymous_page, "shop-market-storefront")


async def test_shot_shop_cafe_mobile(
    shot_anonymous_mobile: Page, marketing_seeded, save_shot
) -> None:
    slug = _shops(marketing_seeded)["cafe"]["slug"]
    await _open_storefront(shot_anonymous_mobile, slug, CAFE_LIGHT)
    await save_shot(shot_anonymous_mobile, "shop-cafe-mobile")


# === Shop: админка (dark, auth) ===


async def test_shot_shop_admin_home(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(shot_desktop_page, f"{api_origin('shop')}/shop/", settle_ms=2500)
    await expect(
        shot_desktop_page.locator("shop-app, shop-home-page").first
    ).to_be_visible(timeout=30_000)
    await save_shot(shot_desktop_page, "shop-admin-home")


async def test_shot_shop_admin_menu(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    shop_id = _shops(marketing_seeded)["cafe"]["id"]
    await _goto(
        shot_desktop_page,
        f"{api_origin('shop')}/shop/{shop_id}/menu",
        settle_ms=3000,
    )
    await save_shot(shot_desktop_page, "shop-admin-menu")


async def test_shot_shop_admin_orders(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    shop_id = _shops(marketing_seeded)["cafe"]["id"]
    await _goto(
        shot_desktop_page,
        f"{api_origin('shop')}/shop/{shop_id}/orders",
        settle_ms=3000,
    )
    await save_shot(shot_desktop_page, "shop-admin-orders")


async def test_shot_shop_admin_builder(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    shop_id = _shops(marketing_seeded)["cafe"]["id"]
    await _goto(
        shot_desktop_page,
        f"{api_origin('shop')}/shop/{shop_id}/builder",
        settle_ms=3500,
    )
    await save_shot(shot_desktop_page, "shop-admin-builder")


# === CRM / NetWorkle ===


async def test_shot_crm_notes(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(shot_desktop_page, f"{api_origin('crm')}/crm/notes", settle_ms=3000)
    await save_shot(shot_desktop_page, "crm-notes")


async def test_shot_crm_entities(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(
        shot_desktop_page, f"{api_origin('crm')}/crm/entities", settle_ms=3000
    )
    await save_shot(shot_desktop_page, "crm-entities")


async def test_shot_crm_graph(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    root_id = str(marketing_seeded["crm"]["graph_root_id"])
    await _goto(
        shot_desktop_page,
        f"{api_origin('crm')}/crm/graph?view=mindmap&root={root_id}",
        settle_ms=4000,
    )
    workspace = shot_desktop_page.locator("crm-graph-workspace")
    await expect(workspace).to_be_visible(timeout=30_000)
    # Цепочка timeline_bounds → lookup → influence гонит WS; первый dispatch
    # может уйти до коннекта — дёргаем перезагрузку явно.
    await workspace.evaluate("(el) => el._reloadAll()")
    # Компактная сцена для кадра — глубина 3 как при клике по тулбару.
    await workspace.evaluate(
        "(el) => { el._maxDepth = 3; el._rebuildGraphByMode(); }"
    )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        nodes = await workspace.evaluate(
            "(el) => (el._graphNodes || []).length"
        )
        if nodes:
            break
        await shot_desktop_page.wait_for_timeout(500)
    else:
        raise AssertionError("crm graph: 0 узлов за 30s")
    # Штатный fit: сбрасывает pan/zoom — viewBox 'meet' кадрирует всю сцену.
    await workspace.evaluate("(el) => { el._fitNonce += 1; }")
    await shot_desktop_page.wait_for_timeout(2500)
    await save_shot(shot_desktop_page, "crm-graph")


async def test_shot_crm_tasks(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(shot_desktop_page, f"{api_origin('crm')}/crm/tasks", settle_ms=3000)
    await save_shot(shot_desktop_page, "crm-tasks")


# === Sync ===


async def test_shot_sync_chat(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    channel_id = str(marketing_seeded["sync"]["main_channel_id"])
    await _goto(
        shot_desktop_page,
        f"{api_origin('sync')}/sync/c/{channel_id}",
        settle_ms=3500,
    )
    await save_shot(shot_desktop_page, "sync-chat")


# === Worktracker ===


async def test_shot_worktracker_board(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    board_id = str(marketing_seeded["worktracker"]["board_id"])
    await _goto(
        shot_desktop_page,
        f"{api_origin('worktracker')}/worktracker/board?board_id={board_id}",
        settle_ms=3000,
    )
    await save_shot(shot_desktop_page, "worktracker-board")


async def test_shot_worktracker_my(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(
        shot_desktop_page, f"{api_origin('worktracker')}/worktracker/my",
        settle_ms=3000,
    )
    await save_shot(shot_desktop_page, "worktracker-my")


# === Wiki ===


async def test_shot_wiki_home(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(shot_desktop_page, f"{api_origin('wiki')}/wiki/", settle_ms=3000)
    await save_shot(shot_desktop_page, "wiki-home")


async def test_shot_wiki_page(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    page_ids = marketing_seeded["wiki"]["page_ids"]
    page_id = page_ids[1] if len(page_ids) > 1 else page_ids[0]
    await _goto(
        shot_desktop_page,
        f"{api_origin('wiki')}/wiki/p/{page_id}",
        settle_ms=2500,
    )
    await expect(
        shot_desktop_page.locator("wiki-page-view .title-input")
    ).to_be_visible(timeout=20_000)
    await save_shot(shot_desktop_page, "wiki-page")


# === Office / Documents ===


async def test_shot_office_documents(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    catalog_id = str(marketing_seeded["office"]["catalog_id"])
    await _goto(
        shot_desktop_page,
        f"{api_origin('office')}/documents/?catalog_id={catalog_id}",
        settle_ms=3500,
    )
    await save_shot(shot_desktop_page, "office-documents")


async def test_shot_office_editor(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    file_ids = marketing_seeded["office"]["file_ids"]
    if not file_ids:
        pytest.fail("office files не загружены: сид marketing_seeded не создал файлы")
    await _goto(
        shot_desktop_page,
        f"{api_origin('office')}/documents/edit/{file_ids[0]}",
        settle_ms=8000,
    )
    await save_shot(shot_desktop_page, "office-editor")


# === Geo ===


async def test_shot_geo_overview(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(shot_desktop_page, f"{api_origin('geo')}/geo/", settle_ms=2000)
    await wait_geo_map_ready(
        shot_desktop_page, sources={"pm-src-roads": 3, "pm-src-addresses": 1}
    )
    await save_shot(shot_desktop_page, "geo-overview")


async def test_shot_geo_map_lab(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(
        shot_desktop_page, f"{api_origin('geo')}/geo/map-lab", settle_ms=2000
    )
    await wait_geo_map_ready(
        shot_desktop_page,
        zoom=15.2,
        sources={"pm-route": 1, "pm-iso": 2, "pm-src-roads": 3},
    )
    await save_shot(shot_desktop_page, "geo-map-lab")


_ROAD_A = (37.6170, 55.7500)
_ROAD_B = (37.6190, 55.7510)


async def test_shot_geo_route_lab(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(
        shot_desktop_page, f"{api_origin('geo')}/geo/route-lab", settle_ms=2000
    )
    await wait_geo_map_ready(shot_desktop_page, zoom=15.8)
    await click_geo_map_at(shot_desktop_page, _ROAD_A)
    await click_geo_map_at(shot_desktop_page, _ROAD_B)
    await wait_geo_map_ready(shot_desktop_page, zoom=15.8, sources={"pm-ov-route": 1})
    await expect(
        shot_desktop_page.locator(".map-metrics")
    ).to_be_visible(timeout=20_000)
    await save_shot(shot_desktop_page, "geo-route-lab")


# === RAG ===


async def test_shot_rag_namespaces(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(shot_desktop_page, f"{api_origin('rag')}/rag/", settle_ms=3000)
    await save_shot(shot_desktop_page, "rag-namespaces")


async def test_shot_rag_search(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(
        shot_desktop_page, f"{api_origin('rag')}/rag/search", settle_ms=3000
    )
    ns_input = shot_desktop_page.locator(
        "platform-field input.field-pill-enum-input"
    ).first
    await ns_input.click()
    await shot_desktop_page.locator(
        ".enum-option", has_text="default"
    ).first.click()
    query = shot_desktop_page.locator(
        "platform-field.query-field input.field-pill-input"
    )
    await query.fill("витрина")
    await shot_desktop_page.locator(".search-btn").click()
    await expect(
        shot_desktop_page.locator(".result-card").first
    ).to_be_visible(timeout=30_000)
    await shot_desktop_page.wait_for_timeout(1000)
    await save_shot(shot_desktop_page, "rag-search")


# === Flows ===


async def test_shot_flows_editor(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    flow_id = str(marketing_seeded["flows"]["flow_id"])
    await _goto(
        shot_desktop_page,
        f"{api_origin('flows')}/flows/{flow_id}/editor",
        settle_ms=5000,
    )
    await expect(
        shot_desktop_page.locator("flow-editor-page")
    ).to_be_visible(timeout=30_000)
    await save_shot(shot_desktop_page, "flows-editor")


async def test_shot_flows_home(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(shot_desktop_page, f"{api_origin('flows')}/flows/", settle_ms=3000)
    await save_shot(shot_desktop_page, "flows-home")


# === Память агента: большой граф знаний ===


async def test_shot_flows_memory_graph(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    """Банк памяти ассистента продаж в NetWorkle Graph — 3D, весь кластер."""
    ns = str(marketing_seeded["flows"]["memory_namespace"])
    root_id = str(marketing_seeded["flows"]["memory_root_entity_id"])
    assert root_id, "memory root entity not seeded"
    await _goto(
        shot_desktop_page,
        f"{api_origin('crm')}/crm/graph?view=3d&root={root_id}&depth=4",
        settle_ms=4000,
    )
    await expect(
        shot_desktop_page.locator("crm-graph-workspace")
    ).to_be_visible(timeout=30_000)
    # Выбираем банк памяти в сайдбаре — раздел «Память агента».
    await shot_desktop_page.locator("crm-sidebar").get_by_text(ns, exact=False).first.click()
    # 3D force-layout укладывается несколько секунд — ждём стабилизации.
    await shot_desktop_page.wait_for_timeout(10_000)
    await save_shot(shot_desktop_page, "flows-memory-graph")


async def test_shot_flows_memory_feed(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    """Лента памяти агента: факты, наблюдения, ментальные модели — как записи NetWorkle."""
    ns = str(marketing_seeded["flows"]["memory_namespace"])
    await _goto(
        shot_desktop_page,
        f"{api_origin('crm')}/crm/entities",
        settle_ms=3000,
    )
    sidebar_ns = shot_desktop_page.locator("crm-sidebar").get_by_text(ns, exact=False).first
    await sidebar_ns.click()
    await shot_desktop_page.wait_for_timeout(3500)
    await save_shot(shot_desktop_page, "flows-memory-feed")


async def test_shot_flows_memory_entity(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    """Карточка наблюдения памяти: прозрачность — цитаты, вытеснение, связи."""
    ids = marketing_seeded["flows"]["memory_entity_ids"]
    assert isinstance(ids, dict)
    entity_id = str(ids.get("Уточнение: у ТехноДар выделен бюджет до 1 млн ₽") or "")
    assert entity_id, "observation entity not seeded"
    ns = str(marketing_seeded["flows"]["memory_namespace"])
    await _goto(
        shot_desktop_page,
        f"{api_origin('crm')}/crm/entities/{entity_id}",
        settle_ms=3000,
    )
    await shot_desktop_page.locator("crm-sidebar").get_by_text(ns, exact=False).first.click()
    await shot_desktop_page.wait_for_timeout(3500)
    await save_shot(shot_desktop_page, "flows-memory-entity")


async def test_shot_flows_memory_editor(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    """Редактор ресурса памяти в редакторе flow: recall-отладчик и мини-граф."""
    flow_id = str(marketing_seeded["flows"]["flow_id"])
    await _goto(
        shot_desktop_page,
        f"{api_origin('flows')}/flows/{flow_id}/editor",
        settle_ms=5000,
    )
    await expect(
        shot_desktop_page.locator("flow-editor-page")
    ).to_be_visible(timeout=30_000)
    # Клик по ноде памяти на канве — открывает редактор ресурса.
    canvas = shot_desktop_page.locator("flows-flow-canvas").first
    clicked = await canvas.evaluate(
        """(el) => {
            const data = el._branchData();
            const nodes = data.nodes || {};
            const memId = Object.keys(nodes).find((id) => nodes[id] && nodes[id].node_type === 'resource');
            if (!memId) return 'no-memory-node';
            const nodeEl = el.querySelector(`[data-node-id="${memId}"]`) || el.querySelector(`#node-${memId}`);
            if (!nodeEl) return 'no-node-el:' + memId;
            nodeEl.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
            return 'clicked:' + memId;
        }"""
    )
    print(f"memory node click: {clicked}")
    await shot_desktop_page.wait_for_timeout(4500)
    await save_shot(shot_desktop_page, "flows-memory-editor")


async def test_shot_flows_code_editor(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    """Редактор code-ноды: Python-код с подсветкой в панели свойств."""
    flow_id = str(marketing_seeded["flows"]["flow_id"])
    await _goto(
        shot_desktop_page,
        f"{api_origin('flows')}/flows/{flow_id}/editor",
        settle_ms=5000,
    )
    await expect(
        shot_desktop_page.locator("flow-editor-page")
    ).to_be_visible(timeout=30_000)
    result = await shot_desktop_page.locator("flow-editor-page").first.evaluate(
        """(el) => {
            try {
                el._editor.selectNode({ nodeId: 'search_kb' });
                return 'ok';
            } catch (e) { return 'err:' + (e && e.message); }
        }"""
    )
    print(f"code node select: {result}")
    await shot_desktop_page.wait_for_timeout(5000)
    await save_shot(shot_desktop_page, "flows-code-editor")


async def test_shot_flows_memory_recall(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    """Редактор ресурса памяти с recall-отладчиком: выбор ресурса + проба."""
    flow_id = str(marketing_seeded["flows"]["flow_id"])
    await _goto(
        shot_desktop_page,
        f"{api_origin('flows')}/flows/{flow_id}/editor",
        settle_ms=5000,
    )
    await expect(
        shot_desktop_page.locator("flow-editor-page")
    ).to_be_visible(timeout=30_000)
    result = await shot_desktop_page.locator("flow-editor-page").first.evaluate(
        """(el) => {
            try {
                const state = el._editor.state;
                const branchData = state && state.branchData;
                const resources = branchData && branchData.resources ? branchData.resources : {};
                const keys = Object.keys(resources);
                const memKey = keys.find((k) => resources[k] && resources[k].resource_type === 'agent_memory');
                if (!memKey) return 'no-memory-resource:' + keys.join(',');
                el._editor.selectResource({ resourceId: memKey });
                return 'ok:' + memKey;
            } catch (e) { return 'err:' + (e && e.message); }
        }"""
    )
    print(f"memory resource select: {result}")
    await shot_desktop_page.wait_for_timeout(4500)
    # Probe: ставим запрос напрямую в состояние редактора и жмём запуск.
    probe = await shot_desktop_page.locator("flow-editor-page").first.evaluate(
        """async (el) => {
            try {
                const deepQuery = (root, selector) => {
                    const direct = root.querySelector(selector);
                    if (direct) return direct;
                    for (const child of root.querySelectorAll('*')) {
                        if (child.shadowRoot) {
                            const found = deepQuery(child.shadowRoot, selector);
                            if (found) return found;
                        }
                    }
                    return null;
                };
                const ed = deepQuery(el.shadowRoot, 'flows-agent-memory-resource-editor');
                if (!ed || !ed.shadowRoot) return 'no-editor';
                ed._probeQuery = 'Что важно ТехноДару при выборе платформы?';
                ed.requestUpdate();
                await new Promise((r) => setTimeout(r, 300));
                const run = ed.shadowRoot.querySelector('.probe-run');
                if (!run) return 'no-run';
                run.click();
                return 'probe-run';
            } catch (e) { return 'err:' + (e && e.message); }
        }"""
    )
    print(f"memory probe: {probe}")
    await shot_desktop_page.wait_for_timeout(6000)
    # Скроллим панель так, чтобы были видны мини-граф и результаты пробы.
    scrolled = await shot_desktop_page.locator("flow-editor-page").first.evaluate(
        """(el) => {
            try {
                const deepQuery = (root, selector) => {
                    const direct = root.querySelector(selector);
                    if (direct) return direct;
                    for (const child of root.querySelectorAll('*')) {
                        if (child.shadowRoot) {
                            const found = deepQuery(child.shadowRoot, selector);
                            if (found) return found;
                        }
                    }
                    return null;
                };
                const ed = deepQuery(el.shadowRoot, 'flows-agent-memory-resource-editor');
                if (!ed || !ed.shadowRoot) return 'no-editor';
                const probe = ed.shadowRoot.querySelector('.probe');
                if (!probe) return 'no-probe';
                probe.scrollIntoView({ block: 'center', behavior: 'instant' });
                return 'scrolled';
            } catch (e) { return 'err:' + (e && e.message); }
        }"""
    )
    print(f"probe scroll: {scrolled}")
    await shot_desktop_page.wait_for_timeout(1500)
    await save_shot(shot_desktop_page, "flows-memory-recall")


# === Linnex Desktop: память агента в реальном окне companion ===


async def test_shot_linnex_desktop_memory(
    shot_desktop_companion,
    marketing_seeded,
    save_shot,
) -> None:
    """Кинематографичный кадр продукта: desktop companion, живой recall и мозг памяти.

    Не имитация интерфейса: окно идёт через настоящий Rust IPC harness, а память —
    через seeded NetWorkle bank ``sales-assistant-memory``. Мокируется только текст LLM.
    """
    import json

    from core.clients.llm.mock import setup_mock_responses_redis
    from core.clients.redis_client import RedisClient
    from core.config import get_settings
    from tests.ui.desktop.harness import open_agent_picker, open_companion
    from tests.ui.e2e_worker import ui_e2e_test_scope

    bridge = shot_desktop_companion
    page: Page = bridge.page
    answer = (
        "По памяти компании: ТехноДар выделил на пилот до 1 млн ₽, решение принимает коллегия, "
        "а Мария Орлова быстрее реагирует на расчёты, чем на общие презентации. Следующий шаг — "
        "отправить ей короткий расчёт стоимости владения и план пилота на 2 недели с импортом базы."
    )
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        await setup_mock_responses_redis(
            redis_client,
            [{"type": "text", "content": answer}],
            test_scope=ui_e2e_test_scope(),
        )
    finally:
        await redis_client.close()

    shell = await open_companion(page, bridge)
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    await open_agent_picker(shell)
    await shell.locator(".agent").filter(has_text="Копилот продаж").first.click()

    chat = shell.locator('platform-flow-ui[flow-id="sales_memory_copilot"]')
    await expect(chat).to_be_visible(timeout=45_000)
    composer = chat.locator('textarea[data-canon="composer"]').first
    await expect(composer).to_be_visible(timeout=45_000)
    await composer.fill("Что мы помним о ТехноДар и какой следующий шаг по сделке?")
    await composer.press("Enter")

    recall_chip = chat.locator(".fu-chip[data-kind='memory']").first
    await expect(recall_chip).to_be_visible(timeout=30_000)
    await expect(chat).to_contain_text("ТехноДар выделил на пилот", timeout=30_000)

    brain = chat.locator("flow-ui-memory-brains button.brain-btn").first
    await expect(brain).to_be_visible(timeout=15_000)
    await brain.click()
    panel = chat.locator("flow-ui-memory-brains .panel").first
    await expect(panel).to_be_visible(timeout=5_000)
    await expect(panel.locator(".graph-zone")).to_contain_text("ТехноДар", timeout=10_000)
    await expect(panel.locator(".feed")).to_contain_text("ТехноДар", timeout=10_000)
    await page.wait_for_timeout(1600)
    await save_shot(page, "linnex-desktop-memory")


# === Лендинг (public, apex) ===


async def test_shot_land_hero(shot_anonymous_page: Page, save_shot) -> None:
    await _goto(shot_anonymous_page, _ui("frontend").apex_origin, settle_ms=3000)
    await dismiss_cookie_banner(shot_anonymous_page)
    await save_shot(shot_anonymous_page, "land-hero")


async def test_shot_land_abilities(shot_anonymous_page: Page, save_shot) -> None:
    await _goto(shot_anonymous_page, _ui("frontend").apex_origin, settle_ms=3000)
    await dismiss_cookie_banner(shot_anonymous_page)
    el = shot_anonymous_page.locator("landing-abilities")
    if await el.count():
        await el.scroll_into_view_if_needed()
        await shot_anonymous_page.wait_for_timeout(1500)
    await save_shot(shot_anonymous_page, "land-abilities")


async def test_shot_land_product_agents(shot_anonymous_page: Page, save_shot) -> None:
    """Cinematic-лендинг AI Studio: hero, память, траверс, canvas, матрица."""
    await _goto(
        shot_anonymous_page,
        f"{_ui('frontend').apex_origin}/products/agents",
        settle_ms=3500,
    )
    await dismiss_cookie_banner(shot_anonymous_page)
    await save_shot(shot_anonymous_page, "land-product-agents-hero")

    # Локаторы Playwright пробивают shadow DOM сами — evaluate не нужен.
    memory_section = shot_anonymous_page.locator("css=#memory")
    await memory_section.scroll_into_view_if_needed()
    await shot_anonymous_page.wait_for_timeout(1500)
    await save_shot(shot_anonymous_page, "land-product-agents-memory")

    filmstrip = shot_anonymous_page.locator("css=.agents-filmstrip")
    await filmstrip.scroll_into_view_if_needed()
    await shot_anonymous_page.wait_for_timeout(1500)
    await save_shot(shot_anonymous_page, "land-product-agents-traverse")

    canvas_section = shot_anonymous_page.locator("css=#canvas")
    await canvas_section.scroll_into_view_if_needed()
    await shot_anonymous_page.wait_for_timeout(1500)
    await save_shot(shot_anonymous_page, "land-product-agents-canvas")

    matrix_section = shot_anonymous_page.locator("css=#matrix")
    await matrix_section.scroll_into_view_if_needed()
    await shot_anonymous_page.wait_for_timeout(1500)
    await save_shot(shot_anonymous_page, "land-product-agents-matrix")

    features_grid = shot_anonymous_page.locator("css=.agents-features-grid")
    await features_grid.scroll_into_view_if_needed()
    await shot_anonymous_page.wait_for_timeout(1500)
    await save_shot(shot_anonymous_page, "land-product-agents-features")

    cta_section = shot_anonymous_page.locator("css=.marketing-cta")
    await cta_section.scroll_into_view_if_needed()
    await shot_anonymous_page.wait_for_timeout(1500)
    await save_shot(shot_anonymous_page, "land-product-agents-cta")


async def test_shot_land_product_agents_en(shot_anonymous_page: Page, save_shot) -> None:
    """EN-зеркало cinematic-лендинга: /en/products/agents."""
    await _goto(
        shot_anonymous_page,
        f"{_ui('frontend').apex_origin}/en/products/agents",
        settle_ms=3500,
    )
    await dismiss_cookie_banner(shot_anonymous_page)
    # Локаль в localStorage фиксируется фикстурой как ru — для зеркала ставим en.
    await shot_anonymous_page.evaluate(
        """() => {
            try { window.localStorage.setItem('platform:core:locale', 'en'); } catch (e) {}
        }"""
    )
    await shot_anonymous_page.reload()
    await shot_anonymous_page.wait_for_timeout(3500)
    await dismiss_cookie_banner(shot_anonymous_page)
    await save_shot(shot_anonymous_page, "land-product-agents-en-hero")
    memory_section = shot_anonymous_page.locator("css=#memory")
    await memory_section.scroll_into_view_if_needed()
    await shot_anonymous_page.wait_for_timeout(1500)
    await save_shot(shot_anonymous_page, "land-product-agents-en-memory")


async def test_shot_land_product_agents_mobile(shot_anonymous_mobile: Page, save_shot) -> None:
    """Mobile-вьюпорт cinematic-лендинга: hero и матрица."""
    await _goto(
        shot_anonymous_mobile,
        f"{_ui('frontend').apex_origin}/products/agents",
        settle_ms=3500,
    )
    await dismiss_cookie_banner(shot_anonymous_mobile)
    await save_shot(shot_anonymous_mobile, "land-product-agents-mobile-hero")
    memory_section = shot_anonymous_mobile.locator("css=#memory")
    await memory_section.scroll_into_view_if_needed()
    await shot_anonymous_mobile.wait_for_timeout(1500)
    await save_shot(shot_anonymous_mobile, "land-product-agents-mobile-memory")
    matrix_section = shot_anonymous_mobile.locator("css=#matrix")
    await matrix_section.scroll_into_view_if_needed()
    await shot_anonymous_mobile.wait_for_timeout(1500)
    await save_shot(shot_anonymous_mobile, "land-product-agents-mobile-matrix")


async def test_shot_land_product_agents_pin(shot_anonymous_motion: Page, save_shot) -> None:
    """Пин-кинематика траверса памяти: середина sticky-траверса с motion."""
    await _goto(
        shot_anonymous_motion,
        f"{_ui('frontend').apex_origin}/products/agents",
        settle_ms=4000,
    )
    await dismiss_cookie_banner(shot_anonymous_motion)
    # Скролл в середину пин-секции: reveal-элементы уже должны быть inview.
    await shot_anonymous_motion.evaluate(
        """() => {
            const deepQuery = (root, selector) => {
                const direct = root.querySelector(selector);
                if (direct) return direct;
                for (const child of root.querySelectorAll('*')) {
                    if (child.shadowRoot) {
                        const found = deepQuery(child.shadowRoot, selector);
                        if (found) return found;
                    }
                }
                return null;
            };
            const strip = deepQuery(document, '.agents-filmstrip');
            if (!strip) return 'no-strip';
            const section = strip.closest('section');
            if (!section) return 'no-section';
            const top = section.getBoundingClientRect().top + window.scrollY;
            const mid = top + (section.offsetHeight - window.innerHeight) * 0.55;
            window.scrollTo(0, mid);
            return 'ok';
        }"""
    )
    await shot_anonymous_motion.wait_for_timeout(2500)
    await save_shot(shot_anonymous_motion, "land-product-agents-pin-mid")


async def test_shot_land_product_shop(shot_anonymous_page: Page, save_shot) -> None:
    await _goto(
        shot_anonymous_page,
        f"{_ui('frontend').apex_origin}/products/shop",
        settle_ms=3000,
    )
    await dismiss_cookie_banner(shot_anonymous_page)
    await save_shot(shot_anonymous_page, "land-product-shop")

# === Stock ===


async def test_shot_stock_home(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(shot_desktop_page, f"{api_origin('stock')}/stock/", settle_ms=3000)
    await save_shot(shot_desktop_page, "stock-home")


async def test_shot_stock_products(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(
        shot_desktop_page, f"{api_origin('stock')}/stock/products",
        settle_ms=3000,
    )
    await save_shot(shot_desktop_page, "stock-products")


async def test_shot_stock_valuation(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(
        shot_desktop_page, f"{api_origin('stock')}/stock/valuation/journal",
        settle_ms=3000,
    )
    await save_shot(shot_desktop_page, "stock-valuation")

# === Console dashboard: витрина сервисов ===


async def test_shot_console_dashboard(
    shot_desktop_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(
        shot_desktop_page, f"{api_origin('frontend')}/dashboard",
        settle_ms=3500,
    )
    await save_shot(shot_desktop_page, "console-dashboard")


async def test_shot_console_dashboard_mobile(
    shot_mobile_page: Page, marketing_seeded, save_shot
) -> None:
    await _goto(
        shot_mobile_page, f"{api_origin('frontend')}/dashboard",
        settle_ms=3500,
    )
    await save_shot(shot_mobile_page, "console-dashboard-mobile")
