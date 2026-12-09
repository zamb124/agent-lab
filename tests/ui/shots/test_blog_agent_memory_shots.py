"""Кадры статьи блога ``ai-agent-memory``: память агента на реальном стеке.

Запуск (после `make test-up`):
    UI_E2E_USE_LVH_ME=1 uv run pytest tests/ui/shots/test_blog_agent_memory_shots.py -v

PNG пишутся в ``tests/ui/shots/out/blog/ai-agent-memory/`` — отсюда их забирает
``scripts.tools.blog_shots_optimize`` в ``apps/frontend/ui/assets/images/blog/ai-agent-memory/``.
Каждый кадр вручную проверяется как картинка статьи перед публикацией.
"""

from __future__ import annotations

import time

import pytest
from playwright.async_api import Page, expect

from tests.ui.shots.conftest import settle_page
from tests.ui.shots.seed_content import api_origin

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(300)]

SLUG = "ai-agent-memory"


async def _goto(page: Page, url: str, *, settle_ms: int = 1500) -> None:
    await page.goto(url, wait_until="domcontentloaded")
    await settle_page(page, settle_ms)
    await page.evaluate("window.scrollTo(0, 0)")


def _memory_ns(seeded: dict[str, object]) -> str:
    flows = seeded["flows"]
    assert isinstance(flows, dict)
    return str(flows["memory_namespace"])


async def _select_memory_namespace(page: Page, ns: str) -> None:
    sidebar_ns = page.locator("crm-sidebar").get_by_text(ns, exact=False).first
    await sidebar_ns.click()
    await page.wait_for_timeout(3000)


async def _open_memory_graph(page: Page, seeded: dict[str, object], *, depth: int) -> None:
    flows = seeded["flows"]
    assert isinstance(flows, dict)
    root_id = str(flows["memory_root_entity_id"])
    assert root_id, "memory root entity not seeded"
    await _goto(
        page,
        f"{api_origin('crm')}/crm/graph?view=3d&root={root_id}&depth={depth}",
        settle_ms=4000,
    )
    await expect(page.locator("crm-graph-workspace")).to_be_visible(timeout=30_000)
    await _select_memory_namespace(page, _memory_ns(seeded))
    # 3D force-layout укладывается несколько секунд — ждём стабилизации.
    await page.wait_for_timeout(10_000)


async def test_shot_blog_memory_cover(
    shot_desktop_page: Page, marketing_seeded, save_blog_shot
) -> None:
    """Обложка статьи: 3D-граф памяти, художественная глубина кадра."""
    await _open_memory_graph(shot_desktop_page, marketing_seeded, depth=4)
    # Плотное кадрирование обложки: fit с малым паддингом и лёгкий поворот камеры,
    # чтобы кластеры заполнили кадр вместо пустых углов.
    framed = await shot_desktop_page.locator("crm-graph-workspace").evaluate(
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
                const canvas = deepQuery(el.shadowRoot || el, 'graph-canvas');
                if (!canvas) return 'no-canvas';
                if (!canvas._graphInstance) return 'no-instance';
                canvas._graphInstance.zoomToFit(400, 30);
                return 'fitted';
            } catch (e) { return 'err:' + (e && e.message); }
        }"""
    )
    print(f"cover framing: {framed}")
    await shot_desktop_page.wait_for_timeout(1200)
    await save_blog_shot(shot_desktop_page, SLUG, "cover")


async def test_shot_blog_memory_graph(
    shot_desktop_page: Page, marketing_seeded, save_blog_shot
) -> None:
    """Тот же граф чуть компактнее — inline-кадр «память как граф знаний»."""
    await _open_memory_graph(shot_desktop_page, marketing_seeded, depth=3)
    await save_blog_shot(shot_desktop_page, SLUG, "memory-graph-3d")


async def test_shot_blog_memory_feed(
    shot_desktop_page: Page, marketing_seeded, save_blog_shot
) -> None:
    """Лента записей памяти: факты и наблюдения — обычные сущности NetWorkle."""
    await _goto(shot_desktop_page, f"{api_origin('crm')}/crm/entities", settle_ms=3000)
    await _select_memory_namespace(shot_desktop_page, _memory_ns(marketing_seeded))
    await shot_desktop_page.wait_for_timeout(1500)
    await save_blog_shot(shot_desktop_page, SLUG, "memory-feed")


async def test_shot_blog_memory_entity_card(
    shot_desktop_page: Page, marketing_seeded, save_blog_shot
) -> None:
    """Карточка наблюдения: цитаты-источники, вытеснение, связи."""
    flows = marketing_seeded["flows"]
    assert isinstance(flows, dict)
    ids = flows["memory_entity_ids"]
    assert isinstance(ids, dict)
    entity_id = str(ids.get("Уточнение: у ТехноДар выделен бюджет до 1 млн ₽") or "")
    assert entity_id, "observation entity not seeded"
    await _goto(
        shot_desktop_page,
        f"{api_origin('crm')}/crm/entities/{entity_id}",
        settle_ms=3000,
    )
    await _select_memory_namespace(shot_desktop_page, _memory_ns(marketing_seeded))
    await shot_desktop_page.wait_for_timeout(1500)
    # Вкладка «Связи»: рёбра наблюдения к фактам — доказательства и вытеснение.
    clicked = await shot_desktop_page.evaluate(
        """() => {
            const deepAll = (root, acc=[]) => {
                for (const el of root.querySelectorAll('*')) {
                    acc.push(el);
                    if (el.shadowRoot) deepAll(el.shadowRoot, acc);
                }
                return acc;
            };
            const all = deepAll(document);
            const tab = all.find((el) =>
                (el.tagName.includes('BUTTON') || el.getAttribute('role') === 'tab' || el.tagName.includes('A'))
                && el.textContent && el.textContent.trim() === 'Связи');
            if (!tab) return 'no-tab';
            tab.click();
            return 'clicked';
        }"""
    )
    print(f"relations tab: {clicked}")
    await shot_desktop_page.wait_for_timeout(2500)
    await save_blog_shot(shot_desktop_page, SLUG, "memory-entity-card")


async def _open_flow_editor(page: Page, flow_id: str) -> None:
    await _goto(page, f"{api_origin('flows')}/flows/{flow_id}/editor", settle_ms=5000)
    await expect(page.locator("flow-editor-page")).to_be_visible(timeout=30_000)


_DEEP_QUERY_JS = """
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
"""


async def test_shot_blog_memory_resource_canvas(
    shot_desktop_page: Page, marketing_seeded, save_blog_shot
) -> None:
    """Канва flow «Ассистент продаж»: память — ресурс на схеме рядом с LLM-нодами."""
    flows = marketing_seeded["flows"]
    assert isinstance(flows, dict)
    await _open_flow_editor(shot_desktop_page, str(flows["flow_id"]))
    await shot_desktop_page.wait_for_timeout(2500)
    await save_blog_shot(shot_desktop_page, SLUG, "memory-resource-canvas")


async def test_shot_blog_memory_recall_debugger(
    shot_desktop_page: Page, marketing_seeded, save_blog_shot
) -> None:
    """Recall-отладчик: пробный запрос и видимый результат — что вспомнит агент."""
    flows = marketing_seeded["flows"]
    assert isinstance(flows, dict)
    await _open_flow_editor(shot_desktop_page, str(flows["flow_id"]))
    selected = await shot_desktop_page.locator("flow-editor-page").first.evaluate(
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
    print(f"memory resource select: {selected}")
    await shot_desktop_page.wait_for_timeout(4500)
    probe = await shot_desktop_page.locator("flow-editor-page").first.evaluate(
        """async (el) => {
            try {
                """ + _DEEP_QUERY_JS + """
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
    assert probe == "probe-run", f"recall-проба не запустилась: {probe}"
    await shot_desktop_page.wait_for_timeout(6000)
    scrolled = await shot_desktop_page.locator("flow-editor-page").first.evaluate(
        """(el) => {
            try {
                """ + _DEEP_QUERY_JS + """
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
    await save_blog_shot(shot_desktop_page, SLUG, "memory-recall-debugger")
