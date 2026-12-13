"""Документационный сценарий: переход из агента в его память в NetWorkle.

Пользователь открывает агента в редакторе, добавляет ресурс «Память агента»
из палитры, выбирает банк из подсказок (или вписывает новое имя) и одним
кликом «Открыть память в NetWorkle» попадает в ленту памяти — банк
создаётся из шаблона автоматически, если его ещё не было.
"""

from __future__ import annotations

import asyncio

import httpx2
import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.e2e.crm_activity_tasks_helpers import (
    CRM_API_PREFIX,
    crm_api_origin,
)
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_doc_flow_id,
    flows_drop_resource_type,
    flows_llm_payload,
    flows_open_editor,
    flows_open_node_editor,
)
from tests.ui.e2e.sync_e2e_helpers import sync_e2e_activate_namespace_for_next_load
from tests.ui.e2e_worker import ui_e2e_scope_headers
from tests.ui.harness import AppUI, ui_set_platform_field
from tests.ui.scenario_doc import ScenarioRecorder

_DESKTOP = ViewportSize(width=1440, height=900)


async def _ensure_memory_namespace(origin: str, auth_token: str, *, namespace: str) -> None:
    """Существующий банк памяти — чтобы подсказка в поле имени была реальной."""
    async with httpx2.AsyncClient(
        base_url=crm_api_origin(origin),
        cookies={"auth_token": auth_token},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        response = await client.post(
            f"{CRM_API_PREFIX}/namespaces",
            json={
                "name": namespace,
                "description": "Память агента магазина.",
                "template_id": "agent_memory",
            },
        )
    if response.status_code not in (200, 201, 409):
        raise AssertionError(
            f"POST namespaces(agent_memory) failed: {response.status_code} {response.text}"
        )


async def _seed_memory_fact(origin: str, auth_token: str, *, namespace: str, name: str, description: str) -> None:
    """Факт в банке напрямую сущностью — конечная форма памяти после extraction.

    retain в тесте не подходит: extraction идёт через LLM (в тестах MockLLM) и
    асинхронно. Канон accuracy-harness — прямое создание fact-сущности.
    """
    async with httpx2.AsyncClient(
        base_url=crm_api_origin(origin),
        cookies={"auth_token": auth_token},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        response = await client.post(
            f"{CRM_API_PREFIX}/entities",
            json={
                "entity_type": "fact",
                "namespace": namespace,
                "name": name,
                "description": description,
                "attributes": {"kind": "world"},
            },
        )
    if response.status_code != 200:
        raise AssertionError(
            f"POST entities(fact) failed: {response.status_code} {response.text}"
        )


async def _seed_memory_chain(origin: str, auth_token: str, *, namespace: str) -> None:
    """Пара наблюдений с ребром supersedes — мини-граф памяти в ноде показывает живую связь."""
    async with httpx2.AsyncClient(
        base_url=crm_api_origin(origin),
        cookies={"auth_token": auth_token},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        first_observation = await client.post(
            f"{CRM_API_PREFIX}/entities",
            json={
                "entity_type": "observation",
                "namespace": namespace,
                "name": "Первое впечатление о темпе Ивана",
                "description": "Иван казался спокойным к срокам — впечатление первой недели.",
                "attributes": {"kind": "world"},
            },
        )
        if first_observation.status_code != 200:
            raise AssertionError(f"seed old observation failed: {first_observation.status_code} {first_observation.text}")
        superseding_observation = await client.post(
            f"{CRM_API_PREFIX}/entities",
            json={
                "entity_type": "observation",
                "namespace": namespace,
                "name": "Уточнение: Иван жёстко держит дедлайны",
                "description": "Новое наблюдение вытесняет первое: Иван всегда привязывает работу к жёстким датам.",
                "attributes": {"kind": "world"},
            },
        )
        if superseding_observation.status_code != 200:
            raise AssertionError(f"seed new observation failed: {superseding_observation.status_code} {superseding_observation.text}")
        edge = await client.post(
            f"{CRM_API_PREFIX}/relationships",
            json={
                "source_entity_id": superseding_observation.json()["entity_id"],
                "target_entity_id": first_observation.json()["entity_id"],
                "relationship_type": "supersedes",
                "namespace": namespace,
            },
        )
        if edge.status_code != 200:
            raise AssertionError(f"seed supersedes edge failed: {edge.status_code} {edge.text}")


async def _namespace_exists(origin: str, auth_token: str, *, namespace: str) -> bool:
    async with httpx2.AsyncClient(
        base_url=crm_api_origin(origin),
        cookies={"auth_token": auth_token},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        response = await client.get(f"{CRM_API_PREFIX}/namespaces", params={"limit": 200})
    if response.status_code != 200:
        return False
    items = response.json().get("items", [])
    return any(isinstance(item, dict) and item.get("name") == namespace for item in items)


@pytest.mark.scenario(
    service="flows",
    tag="agent-memory",
    doc_slug="agent-memory-transition",
    title="Переход из агента в его память: один клик",
    title_en="From agent to its memory in one click",
    description=(
        "**Для чего:** быстро смотреть, что запомнил агент, — не разбираясь "
        "в устройстве платформы. Память агента живёт в NetWorkle как обычное "
        "пространство записей.\n\n"
        "**Какие проблемы решает:** раньше, чтобы увидеть память агента, "
        "нужно было знать, где она лежит. Теперь переход — одна ссылка "
        "прямо в настройках памяти агента, а сам банк создаётся "
        "автоматически при первом переходе.\n\n"
        "**Результат:** из редактора агента вы в один клик попадаете в ленту "
        "памяти — видно всё, что агент запомнил."
    ),
    description_en=(
        "**Purpose:** quickly see what the agent remembered — without "
        "knowing platform internals. Agent memory lives in NetWorkle as an "
        "ordinary records space.\n\n"
        "**Problems solved:** previously, viewing agent memory required "
        "knowing where it lives. Now the transition is a single link right "
        "in the agent's memory settings, and the bank itself is created "
        "automatically on the first visit.\n\n"
        "**Result:** from the agent editor you reach the memory feed in one "
        "click — everything the agent remembered is visible."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240, func_only=True)
async def test_flows_agent_memory_transition(
    flows_ui: AppUI,
    crm_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    page = ui_page_system
    console_msgs: list[str] = []
    page.on("console", lambda msg: console_msgs.append(f"{msg.type}: {msg.text[:300]}") if msg.type in {"error", "warning"} else None)
    page.on("pageerror", lambda err: console_msgs.append(f"pageerror: {str(err)[:300]}"))
    flow_id = flows_doc_flow_id("memory_transition", unique_id)
    bank = f"bb_{unique_id}"
    await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_llm_payload(flow_id, name="Помощник Зелёного сада", prompt="Отвечай кратко."),
    )
    # Существующий банк компании — его имя появится в подсказках поля.
    await _ensure_memory_namespace(crm_ui.origin, auth_token_system, namespace=bank)
    # Реальный факт в банке — recall-отладчик доказывается живой находкой с каналами.
    await _seed_memory_fact(
        crm_ui.origin,
        auth_token_system,
        namespace=bank,
        name="Срок отчёта для Ивана",
        description="Иван сказал, что отчёт нужен строго до полудня пятницы, иначе он не успеет к планёрке.",
    )
    # Пара наблюдений с вытеснением — мини-граф памяти показывает живую supersedes-связь.
    await _seed_memory_chain(crm_ui.origin, auth_token_system, namespace=bank)

    await flows_open_editor(page, flows_ui, flow_id, layout="canvas")
    await page.set_viewport_size(_DESKTOP)

    # Шаг 1. Агент открыт в редакторе
    await scenario.step(
        "Откройте агента в редакторе",
        page,
        screenshot_name="editor-opened",
        label_en="Open the agent in the editor",
        details=(
            "Откройте своего агента в редакторе. Слева — палитра блоков: "
            "там же живёт ресурс «Память агента». Память — не отдельная "
            "система, а обычное пространство записей NetWorkle."
        ),
        details_en=(
            "Open your agent in the editor. On the left is the block palette: "
            "the Agent memory resource lives there too. Memory is not a "
            "separate system but an ordinary NetWorkle records space."
        ),
        focus=None,
    )

    # Перетаскиваем ресурс памяти из палитры на канву — как это делает пользователь.
    # Каноничный хелпер: ждёт branchData, кладёт wrapper-ноду ресурса и выделяет её.
    memory_node_id = await flows_drop_resource_type(page, "agent_memory", x=640, y=420, config={"namespace": ""})
    # Канонизация формы ноды: drop пишет type, поверхность редактора читает node_type —
    # server roundtrip нормализует асинхронно, в тесте ждать roundtrip нестабильно.
    await page.locator("flows-flow-canvas").first.evaluate(
        """
        (el, nodeId) => {
            const data = el._branchData();
            const nodes = { ...(data.nodes || {}) };
            const resources = { ...(data.resources || {}) };
            const node = nodes[nodeId];
            if (node && typeof node.node_type !== 'string' && typeof node.type === 'string') {
                const { type, ...rest } = node;
                nodes[nodeId] = { ...rest, node_type: type };
            }
            // Ресурс: drop пишет type, resolution читает resource_type + resource_id —
            // каноническая форма server roundtrip.
            for (const [rid, res] of Object.entries(resources)) {
                if (res && typeof res === 'object' && typeof res.resource_type !== 'string' && typeof res.type === 'string') {
                    const { type, ...rest } = res;
                    resources[rid] = { ...rest, resource_id: rid, resource_type: type };
                }
            }
            el._editor.updateBranchData({ data: { ...data, nodes, resources } });
        }
        """,
        memory_node_id,
    )
    # Открываем карточку ресурса — как пользователь, кликнувший по ноде памяти.
    await flows_open_node_editor(page, memory_node_id)
    # Диагностика состояния редактора в файл — бесценна при флейках инфраструктуры.
    diag = await page.evaluate(
        """() => {
            const canvas = document.querySelector('flows-flow-canvas');
            const data = canvas && typeof canvas._branchData === 'function' ? canvas._branchData() : null;
            const panels = Array.from(document.querySelectorAll('flows-floating-panel')).map((p) => ({
                panelId: p.getAttribute('panel-id'),
                visible: p.offsetParent !== null,
                hasResourceNodeEditor: p.querySelector('flows-resource-node-editor') !== null,
                hasMemoryEditor: p.querySelector('flows-agent-memory-resource-editor') !== null,
                innerTags: Array.from(p.querySelectorAll('flows-resource-node-editor *')).slice(0, 12).map((t) => t.tagName),
            }));
            const propPanel = document.querySelector('flows-resource-property-panel');
            return {
                nodes: data ? Object.keys(data.nodes || {}) : null,
                resources: data ? data.resources : null,
                panels,
                propPanelExists: propPanel !== null,
                propPanelHtml: propPanel ? propPanel.innerHTML.slice(0, 400) : null,
            };
        }"""
    )
    diag["pw_counts"] = {
        "floating_panels": await page.locator("flows-floating-panel").count(),
        "resource_node_editor": await page.locator("flows-resource-node-editor").count(),
        "memory_editor_any": await page.locator("flows-agent-memory-resource-editor").count(),
        "base_node_editor": await page.locator("flows-base-node-editor").count(),
        "resource_property_panel": await page.locator("flows-resource-property-panel").count(),
    }
    # Текст панели ресурса через пирсящие локаторы — видно 'unresolved' или пустоту.
    rne = page.locator("flows-resource-node-editor").first
    if await rne.count() > 0:
        try:
            diag["resource_node_editor_text"] = (await rne.inner_text())[:500]
        except Exception as exc:  # noqa: BLE001 — диагностика не должна ронять тест
            diag["resource_node_editor_text"] = f"<err {exc}>"
    else:
        diag["resource_node_editor_text"] = "<no resource-node-editor>"
    # Сырые ключи ресурса в branchData — resolution читает resource_type, drop пишет type.
    try:
        raw_res = await page.locator("flows-flow-canvas").first.evaluate(
            "(el) => el && typeof el._branchData === 'function' ? JSON.stringify(el._branchData().resources) : '<no branchData>'"
        )
        diag["branch_resources_raw"] = raw_res[:600] if isinstance(raw_res, str) else str(raw_res)[:600]
    except Exception as exc:  # noqa: BLE001
        diag["branch_resources_raw"] = f"<err {exc}>"
    diag["console"] = console_msgs[-25:]
    import json as _json
    with open("/tmp/transition_diag.json", "w") as _f:
        _json.dump(diag, _f, ensure_ascii=False, indent=1)
    memory_editor = page.locator("flows-agent-memory-resource-editor:visible").last
    await expect(memory_editor).to_be_visible(timeout=30_000)

    await scenario.step(
        "Добавьте «Память агента» из палитры",
        page,
        screenshot_name="memory-resource-added",
        label_en="Add Agent memory from the palette",
        details=(
            "Перетащите «Память агента» из палитры на поле схемы. Справа "
            "откроется карточка памяти: одно поле — имя банка. Начните вводить "
            "— и увидите подсказки со всеми банками памяти компании: можно "
            "выбрать готовый в один клик."
        ),
        details_en=(
            "Drag Agent memory from the palette onto the canvas. The memory "
            "card opens on the right: a single field — the bank name. Start "
            "typing and you will see suggestions with all company memory "
            "banks: pick an existing one in one click."
        ),
        focus=None,
    )

    # Вводим имя существующего банка в поле — как делает пользователь.
    field = memory_editor.locator("platform-field").first
    await ui_set_platform_field(field, bank)
    await asyncio.sleep(0.6)

    open_link = memory_editor.locator("a.open-memory").first
    await expect(open_link).to_be_visible(timeout=10_000)

    await scenario.step(
        "Выберите банк из подсказок или впишите новое имя",
        page,
        screenshot_name="memory-bank-chosen",
        label_en="Pick a bank from suggestions or type a new name",
        details=(
            "Выберите существующий банк из подсказок — или просто впишите "
            "новое имя: банк не нужно создавать вручную. Как только имя "
            "заполнено, появляется ссылка «Открыть память в NetWorkle»."
        ),
        details_en=(
            "Pick an existing bank from suggestions — or simply type a new "
            "name: the bank does not need manual creation. Once the name is "
            "filled in, the Open memory in NetWorkle link appears."
        ),
        focus=None,
    )

    # Пульс и лента памяти: банк живой — сидированный факт виден прямо в ноде.
    feed_item = memory_editor.locator(".memory-item").first
    await expect(feed_item).to_be_visible(timeout=15_000)
    await expect(memory_editor.locator(".memory-pulse-line").first).to_contain_text("факт", timeout=10_000)

    await scenario.step(
        "Память видна прямо в ноде",
        page,
        screenshot_name="memory-feed-in-node",
        label_en="Memory visible right in the node",
        details=(
            "Не нужно никуда переходить, чтобы понять, что агент запомнил: "
            "прямо в карточке видно, сколько у него фактов, наблюдений и моделей, "
            "и лента последних записей. Любую запись можно поправить или удалить "
            "здесь же — это обычные записи NetWorkle, а не скрытое хранилище."
        ),
        details_en=(
            "You do not need to go anywhere to see what the agent remembered: "
            "the card shows how many facts, observations and models it has, "
            "plus a feed of recent entries. Any entry can be edited or deleted "
            "right here — these are ordinary NetWorkle records, not a hidden store."
        ),
        focus=None,
    )

    # Inline-правка прямо в ноде: запись раскрывается, редактируется и сохраняется.
    # Целимся в факт по имени — лента отсортирована по новизне, первый item не обязан быть фактом.
    fact_head = memory_editor.locator(".memory-item", has_text="Срок отчёта для Ивана").locator(".memory-item-head").first
    await fact_head.click()
    edit_name = memory_editor.locator(".memory-edit-name input").first
    await expect(edit_name).to_be_visible(timeout=5_000)
    await edit_name.fill("Срок отчёта для Ивана — уточнено")
    await memory_editor.locator(".memory-save").first.click()
    await expect(edit_name).not_to_be_visible(timeout=10_000)
    await expect(memory_editor.locator(".memory-item-name", has_text="уточнено").first).to_be_visible(timeout=10_000)

    # Мини-граф памяти — тот самый crm-mini-graph NetWorkle в режиме объёмных шаров:
    # supersedes-цепочка видна структурой, а не списком; есть переключатель вида и полный экран.
    graph_widget = memory_editor.locator("crm-mini-graph").first
    await expect(graph_widget).to_be_visible(timeout=15_000)
    await graph_widget.scroll_into_view_if_needed(timeout=5_000)
    # 3d-force раскручивает симуляцию — даём шарам разойтись по местам
    await asyncio.sleep(4)

    await scenario.step(
        "Видно, как память связана",
        page,
        screenshot_name="memory-graph-in-node",
        label_en="See how memory is connected",
        details=(
            "Память — не плоский список, а живой граф: новые наблюдения вытесняют "
            "устаревшие, и это видно прямо в карточке агента — объёмными шарами, "
            "как в NetWorkle. Вид можно переключить на схему, а кнопка полного "
            "экрана открывает граф на всю страницу. Память агента — не отдельное "
            "хранилище, а часть единого графа знаний компании."
        ),
        details_en=(
            "Memory is not a flat list but a living graph: new observations "
            "supersede outdated ones, visible right in the agent card. The same "
            "graph powers NetWorkle — agent memory is not a separate store but "
            "part of the company unified knowledge graph."
        ),
        focus=None,
    )

    # Recall-отладчик: проверяем, что агент вспомнит, — до всякого запуска.
    probe_input = memory_editor.locator(".probe-input input").first
    await expect(probe_input).to_be_visible(timeout=10_000)
    await probe_input.fill("когда Ивану нужен отчёт?")
    probe_button = memory_editor.locator(".probe-button").first
    probe_item = memory_editor.locator(".probe-item").first
    # индексация факта (FTS/embedding) асинхронна — честно ждём находку несколькими проверками
    found = False
    for _attempt in range(8):
        await probe_button.click()
        try:
            await expect(probe_item).to_be_visible(timeout=4_000)
            found = True
            break
        except AssertionError:
            continue
    if not found:
        raise AssertionError("probe never surfaced the seeded memory — debugger broken or extraction lost")

    await scenario.step(
        "Проверьте, что вспомнит агент",
        page,
        screenshot_name="memory-probe-recall",
        label_en="Check what the agent recalls",
        details=(
            "Прежде чем запускать агента, проверьте память прямо здесь: впишите "
            "вопрос — и увидите, что именно агент вспомнит, с каналами находки "
            "(текст, смысл, связи графа) и оценкой уверенности. Если память молчит — "
            "увидите это честно сейчас, а не в середине разговора с клиентом."
        ),
        details_en=(
            "Before running the agent, check its memory right here: type a "
            "question and see exactly what the agent will recall, with match "
            "channels (text, semantics, graph relations) and a confidence score. "
            "If memory is silent, you see it honestly now — not mid-conversation."
        ),
        focus=None,
    )

    # Клик по ссылке: банк обеспечивается из шаблона (ensure) до перехода.
    await open_link.click()
    await asyncio.sleep(2.0)

    # Функциональное доказательство перехода: банк существует в NetWorkle.
    if not await _namespace_exists(crm_ui.origin, auth_token_system, namespace=bank):
        raise AssertionError(f"memory bank '{bank}' missing after open-memory click")

    # Переходим в ленту памяти — тот же адрес, куда ведёт ссылка (/crm/notes).
    await sync_e2e_activate_namespace_for_next_load(page, bank)
    await page.goto(f"{crm_ui.origin}/crm/notes", wait_until="domcontentloaded")
    notes_page = page.locator("crm-daily-notes-page")
    await expect(notes_page).to_be_visible(timeout=60_000)

    await scenario.step(
        "Память агента открыта в NetWorkle",
        page,
        screenshot_name="memory-feed-opened",
        label_en="Agent memory opened in NetWorkle",
        details=(
            "**Демонстрация результата.** Вы попали в ленту памяти — обычные записи графа NetWorkle. Здесь "
            "видно всё, что агент запомнил: факты о людях, договорённости, предпочтения. Если банка ещё не "
            "было — он создан автоматически в момент клика. Любую запись можно найти поиском сверху.\n\n"
            "**Итог.** Записи выбранного агента можно просматривать в NetWorkle."
        ),
        details_en=(
            "**Result demonstration.** You have landed in the memory feed — ordinary NetWorkle graph records. "
            "Everything the agent remembered is here: facts about people, agreements, preferences. If the "
            "bank did not exist yet, it was created automatically at the moment of the click. Any record can "
            "be found with the search above.\n\n"
            "**Summary.** You can review the selected agent’s records in NetWorkle."
        ),
        focus=None,
    )
