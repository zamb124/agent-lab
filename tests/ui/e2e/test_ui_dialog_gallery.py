"""Снимки отдельных диалогов в штатном стеке приложения.

Входные данные — примеры для формы. Здесь не отправляем формы, сценарии
сохранения и интеграции проверяются предметными тестами сервисов.
"""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Locator, Page, expect

from tests.fixtures.shop import API_PREFIX as SHOP_API
from tests.fixtures.test_database_env import TEST_NETWORKLE_PORT, TEST_RAG_PORT
from tests.ui.e2e.networkle_activity_tasks_helpers import (
    networkle_api_create_entity,
    networkle_api_ensure_namespace,
)
from tests.ui.e2e.office_e2e_helpers import office_api_create_catalog
from tests.ui.e2e.sync_e2e_helpers import sync_api_create_group_channel
from tests.ui.e2e.ui_gallery import (
    CO,
    CRAWL_PAGE,
    CRAWL_PATH,
    SYSTEM_FRONTEND,
    VIEWPORTS,
    capture_dialog,
)
from tests.ui.e2e.wiki_e2e_helpers import wiki_api_create_page
from tests.ui.e2e.worktracker_e2e_helpers import (
    worktracker_api_create_board,
    worktracker_api_create_work_item,
)
from tests.ui.e2e_worker import ui_e2e_company_id, ui_e2e_scope_headers
from tests.ui.harness import ui_form_submit

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(90)]

_HOSTS = {
    "networkle": f"{TEST_NETWORKLE_PORT}/networkle/entities",
    "frontend": "9004/dashboard",
    "flows": "9001/flows/example_react/editor",
    "stock": "9026/stock/products",
    "geo": "9028/geo/sources",
    "office": "9008/documents/",
    "sync": "9005/sync/",
    "wiki": "9023/wiki/",
    "worktracker": "9021/worktracker/board",
    "rag": f"{TEST_RAG_PORT}/rag/search",
    "shop": "9027/shop/",
}

_PROFILE = {
    "refresh_interval_seconds": 3600, "max_urls_per_domain_per_tick": 20,
    "max_domains_per_tick": 4, "max_urls_per_batch": 80, "http_concurrency": 4,
    "sitemap_stale_after_seconds": 86400, "browser_fallback_enabled": False,
    "denylist_domains": [], "include_url_patterns": [], "exclude_url_patterns": [], "exclude_extensions": [],
}
_PROPS: dict[str, dict[str, object]] = {
    "networkle.activity_task_create": {"namespace": "default"},
    "networkle.namespace": {"mode": "create"},
    "flows.raw_json": {"value": {"status": "ready", "orders": [{"title": "Отгрузка", "count": 12}]}},
    "sync.channel_create": {"namespace": "default"},
    "sync.namespace_settings": {"name": "default"},
    "frontend.crawl_domain_edit": {"domain": "example.org", "status": "active", "refresh_interval_seconds": 3600,
                                   "include_url_patterns": [], "exclude_url_patterns": []},
    "frontend.crawl_profile_settings": {"profile": _PROFILE},
    "frontend.crawl_url_add": {"domain": "example.org"},
    "frontend.api_key_edit": {"item": {"key_id": "preview", "name": "Интеграция со складом"}},
    "frontend.access_why": {"objectType": "namespace", "objectKey": "default", "objectTitle": "Основное пространство"},
    "office.document_rename": {"fileId": "report", "currentTitle": "Отчёт о поставках.docx"},
    "flows.code": {"title": "Подготовить данные", "language": "python", "code": "return {'count': len(items)}"},
    "flows.code_docs": {"language": "python"},
    "flows.branch_create": {"flowId": "example_react"},
    "flows.edge_condition": {"edgeIndex": 0},
    "flows.variable_editor": {"flowId": "example_react"},
    "flows.variable_mapping": {"fromNodeName": "Источник", "targetNodeName": "Агент", "sourcePath": "items"},
    "flows.interface_html_editor": {"block": {"type": "html", "source": "<h2>Поставки</h2>", "fields": []}, "sampleState": {}},
    "flows.span_details": {"span": {"name": "Подготовка контекста", "attributes": {}, "duration_ms": 180}},
    "wiki.import_report": {"notices": [{"kind": "unresolved_page_link", "detail": "График поставок", "line": 16}]},
    "wiki.outline": {"outline": [{"pos": 1, "text": "Введение", "level": 1}], "tab": "outline"},
    "wiki.public_tree": {"nodes": [
        {"id": "intro", "label": "Введение", "icon": "file-text", "parent_id": None, "has_children": True},
        {"id": "plan", "label": "План поставок", "icon": "file-text", "parent_id": "intro", "has_children": False},
    ], "selectedId": "plan"},
    "stock.valuation_correction": {
        "productName": "Молоко", "layer": {"layer_id": "preview", "entry_no": 7, "quantity": 8, "unit_cost": 85},
    },
    "stock.product": {"initialName": "Молоко"},
    "geo.feature_admin": {"action": "feature-suppress", "entity": "building", "osmId": 42, "featureTitle": "Склад"},
    "sync.call_incoming": {"callerDisplayName": "Анна Петрова", "channelDisplayName": "Поставки", "callType": "audio"},
    "platform.catalog_product_picker": {"suggestOpName": "shop/catalog_products_suggest"},
}

# Привязка к настоящему тегу ловит случай, когда по kind открылось другое окно.
_CRAWL_DIALOGS = {
    "frontend.crawl_domain_add": "frontend-crawl-domain-add-modal",
    "frontend.crawl_domain_edit": "frontend-crawl-domain-edit-modal",
    "frontend.crawl_profile_settings": "frontend-crawl-profile-settings-modal",
    "frontend.crawl_url_add": "frontend-crawl-url-add-modal",
    "frontend.crawl_url_detail": "frontend-crawl-url-detail-modal",
}

_DIALOGS = {
    "networkle.access_request": "networkle-access-request-modal",
    "networkle.activity_task_create": "networkle-activity-task-create-modal",
    "networkle.entity_delete": "networkle-entity-delete-modal",
    "networkle.entity_merge": "networkle-entity-merge-modal",
    "networkle.entity_type_create_mode": "networkle-entity-type-create-mode-modal",
    "networkle.entity_type_preset_picker": "networkle-entity-type-preset-picker-modal",
    "networkle.knowledge_import": "networkle-knowledge-import-modal",
    "platform.work_item": "platform-work-item-modal",
    "networkle.namespace": "networkle-namespace-modal",
    "networkle.note_graph": "networkle-note-graph-modal",
    "networkle.share": "networkle-share-modal",
    "networkle.workspace_picker": "networkle-workspace-picker-sheet",
    "flows.agent_skill_create": "flows-agent-skill-create-modal",
    "flows.agent_skill_import": "flows-agent-skill-import-modal",
    "flows.agent_skill_picker": "flows-agent-skill-picker-modal",
    "flows.api_console": "flows-api-console-modal",
    "flows.branch_create": "flows-branch-create-modal",
    "flows.browser_preview": "flows-browser-preview-modal",
    "flows.canvas_help": "flows-canvas-help-modal",
    "flows.code": "flows-code-modal",
    "flows.code_docs": "flows-code-docs-modal",
    "flows.code_examples": "flows-code-examples-modal",
    "flows.code_node_drop": "flows-code-node-drop-modal",
    "flows.code_node_templates": "flows-library-picker-modal",
    "flows.edge_condition": "flows-edge-condition-modal",
    "flows.embedded_tool_config": "flows-embedded-tool-config-modal",
    "flows.employee_settings": "flows-employee-settings-modal",
    "flows.flow_create": "flows-flow-create-modal",
    "flows.flow_edit": "flows-flow-edit-modal",
    "flows.incoming_policy": "flows-incoming-policy-modal",
    "flows.integrations": "flows-integrations-modal",
    "flows.interface_html_editor": "flows-interface-html-editor-modal",
    "flows.interface_template": "flows-interface-template-modal",
    "flows.logs": "flows-logs-modal",
    "flows.mcp_servers": "flows-mcp-servers-modal",
    "flows.node_run_result": "flows-node-run-result-modal",
    "flows.preview_share": "flows-preview-share-modal",
    "flows.raw_json": "flows-raw-json-modal",
    "flows.sessions": "flows-sessions-modal",
    "flows.span_details": "flows-span-details-modal",
    "flows.state": "flows-state-modal",
    "flows.tool_create": "flows-tool-create-modal",
    "flows.tool_picker": "flows-library-picker-modal",
    "flows.tracing": "flows-tracing-modal",
    "flows.trigger_editor": "flows-trigger-editor-modal",
    "flows.triggers": "flows-triggers-modal",
    "flows.variable_editor": "flows-variable-editor-modal",
    "flows.variable_mapping": "flows-variable-mapping-modal",
    "flows.variables": "flows-variables-modal",
    "frontend.access_why": "frontend-access-why-sheet",
    "frontend.ai_custom_provider_create": "frontend-ai-custom-provider-modal",
    "frontend.api_key_create": "frontend-create-api-key-modal",
    "frontend.api_key_edit": "frontend-edit-api-key-modal",
    "frontend.balance_grant": "frontend-balance-grant-modal",
    "frontend.billing_topup": "frontend-topup-modal",
    "frontend.embed_create": "frontend-create-embed-modal",
    "frontend.lead_form": "frontend-lead-form-modal",
    "frontend.namespace_create": "frontend-namespace-create-modal",
    "frontend.scheduler_task_create": "frontend-create-scheduler-task-modal",
    "frontend.system_access": "frontend-system-access-modal",
    "geo.address_editor": "geo-address-editor-modal",
    "geo.feature_admin": "geo-feature-admin-modal",
    "geo.region_editor": "geo-region-editor-modal",
    "office.access": "office-access-modal",
    "office.catalog_create": "office-catalog-create-modal",
    "office.catalog_edit": "office-catalog-edit-modal",
    "office.catalog_members": "office-catalog-members-modal",
    "office.catalog_picker": "office-catalog-picker-sheet",
    "office.catalog_rag": "office-catalog-rag-modal",
    "office.document_create_empty": "office-document-create-empty-modal",
    "office.document_rename": "office-document-rename-modal",
    "office.document_upload": "office-document-upload-modal",
    "office.namespace_create": "office-namespace-create-modal",
    "office.workspace_picker": "office-workspace-picker-sheet",
    "platform.calendar": "platform-calendar-modal",
    "platform.catalog_product_picker": "platform-catalog-product-picker",
    "platform.company_create": "company-modal",
    "platform.company_variable_editor": "platform-company-variable-editor-modal",
    "platform.mail": "platform-mail-modal",
    "platform.services": "platform-services-modal",
    "platform.user_info": "platform-user-info-modal",
    "platform.zone_editor": "platform-zone-editor-modal",
    "rag.namespace_create": "rag-namespace-create-modal",
    "shop.banner": "shop-banner-modal",
    "shop.product": "shop-product-modal",
    "shop.shelf": "shop-shelf-modal",
    "stock.location": "stock-location-modal",
    "stock.product": "stock-product-modal",
    "stock.valuation_correction": "stock-valuation-correction-modal",
    "stock.valuation_revalue": "stock-valuation-revalue-modal",
    "sync.call_incoming": "sync-call-incoming-modal",
    "sync.channel_create": "sync-channel-create-modal",
    "sync.channel_edit": "sync-channel-edit-modal",
    "sync.channel_members_add": "sync-channel-members-add-modal",
    "sync.channel_notifications": "sync-channel-notifications-modal",
    "sync.forward": "sync-forward-modal",
    "sync.namespace_settings": "sync-namespace-modal",
    "wiki.import_report": "wiki-import-report-modal",
    "wiki.move_page": "wiki-move-page-modal",
    "wiki.outline": "wiki-outline-sheet",
    "wiki.page_access": "wiki-page-access-modal",
    "wiki.public_tree": "wiki-public-tree-sheet",
    "wiki.tree": "wiki-tree-sheet",
    "wiki.workspace_picker": "wiki-workspace-picker-sheet",
    "worktracker.board_create": "worktracker-board-create-modal",
    "worktracker.board_settings": "worktracker-board-settings-modal",
    "worktracker.task_properties": "worktracker-task-properties-sheet",
    "worktracker.work_item_create": "worktracker-work-item-create-modal",
}


async def _examples(page: Page, kind: str, origin: str, auth_token: str, uid: str) -> dict[str, object]:
    if kind == "flows.browser_preview":
        # В локальном стеке вместо удалённого браузера открываем собственную страницу приложения.
        return {"viewerUrl": f"{origin}/flows/skills", "currentUrl": "/flows/skills"}
    if kind == "frontend.crawl_url_detail":
        # Готовое состояние операции для показа вкладок, без внешнего краулинга.
        await page.locator("frontend-app").evaluate("""app => {
            const title = 'Сроки доставки';
            const metadata = {content_type: 'guide', language: 'ru', primary_topic: 'delivery',
                              audience: 'consumer', topic_tags: [], category_path: []};
            app.dispatch('search/crawl_url_detail/succeeded', {request: {crawl_url_id: 'delivery'}, result: {
                url: {crawl_url_id: 'delivery', url: 'https://example.org/delivery', domain: 'example.org',
                      crawl_status: 'indexed', fetch_transport: 'http', document_id: 'delivery',
                      structural_signals: {title, language: 'ru', author: 'Отдел логистики', content_type_hint: 'guide'}},
                extract_title: title, extract_markdown: 'Заказы доставляем ежедневно.',
                indexed_content: {document_name: title, markdown: 'Заказы доставляем ежедневно.',
                                  filter_metadata: metadata, page_summary: 'Условия доставки заказов.'},
            }});
        }""")
        return {"crawl_url_id": "delivery"}
    if kind == "networkle.knowledge_import":
        await page.locator("networkle-app").evaluate(
            """(app, company) => app.dispatch('ui/namespace/select_requested', {
                company_id: company, selection: 'default',
            })""", ui_e2e_company_id(),
        )
    if kind in {"networkle.entity_delete", "networkle.entity_merge", "networkle.access_request", "networkle.share", "networkle.note_graph"}:
        namespace = f"gallery_{uid}"
        await networkle_api_ensure_namespace(origin, auth_token, namespace=namespace)
        entity = await networkle_api_create_entity(
            origin, auth_token, entity_type="note", namespace=namespace, name="График поставок",
        )
        if kind == "networkle.entity_merge":
            other = await networkle_api_create_entity(
                origin, auth_token, entity_type="note", namespace=namespace, name="План поставок",
            )
            return {"entityIdA": entity, "entityIdB": other}
        return {"noteId" if kind == "networkle.note_graph" else "entityId": entity}
    if kind in {"platform.work_item", "worktracker.board_settings", "worktracker.work_item_create", "worktracker.task_properties"}:
        board = await worktracker_api_create_board(origin, auth_token, name=f"Поставки {uid}")
        if kind in {"worktracker.board_settings", "worktracker.work_item_create"}:
            return {"boardId": board["board_id"]}
        task = await worktracker_api_create_work_item(origin, auth_token, {
            "title": "Согласовать сроки", "kind": "generic", "board_id": board["board_id"], "board_column_id": "todo",
        })
        return {"workItemId": task["work_item_id"]}
    if kind in {"wiki.tree", "wiki.move_page", "wiki.page_access"}:
        page_id = await wiki_api_create_page(
            origin, auth_token, namespace="default", title=f"Порядок отгрузки {uid}", markdown="Проверка остатков",
        )
        if kind == "wiki.tree":
            await page.reload(wait_until="networkidle")
            return {"activePageId": page_id}
        return {"pageId": page_id}
    if kind in {
        "office.catalog_edit", "office.catalog_members", "office.catalog_rag", "office.access",
        "office.document_create_empty", "office.document_upload",
    }:
        title = "Договоры"
        catalog = await office_api_create_catalog(origin, auth_token, uid, namespace="default", title_prefix=title)
        if kind == "office.access":
            return {"resourceKind": "catalog", "resourceId": catalog, "resourceTitle": title}
        if kind == "office.catalog_edit":
            return {"catalogId": catalog, "title": title, "companyVisible": True}
        if kind == "office.catalog_members":
            return {"catalogId": catalog, "catalogTitle": title, "companyVisible": True}
        if kind == "office.catalog_rag":
            return {"catalogId": catalog, "catalogTitle": title}
        return {"catalogId": catalog}
    if kind in {
        "flows.api_console", "flows.employee_settings", "flows.flow_edit", "flows.preview_share",
        "flows.sessions", "flows.trigger_editor", "flows.triggers",
    }:
        return {"flowId": "example_react"}
    if kind in {"shop.banner", "shop.shelf", "shop.product"}:
        response = await page.request.post(
            f"{origin}{SHOP_API}/shops", headers=ui_e2e_scope_headers(),
            data={"name": f"Кофейня {uid}", "slug": f"gallery-{uid}"},
        )
        assert response.ok, response.status
        return {"shopId": (await response.json())["shop_id"]}
    if kind in {"sync.channel_members_add", "sync.channel_notifications", "sync.channel_edit", "sync.forward"}:
        channel = await sync_api_create_group_channel(origin, auth_token, f"Поставки {uid}")
        await page.goto(f"{origin}/sync/c/{channel}", wait_until="domcontentloaded")
        await page.locator("sync-app platform-modal-stack").first.wait_for(state="attached")
        await page.wait_for_load_state("networkidle")
        if kind == "sync.forward":
            return {"message": {"channel_id": channel, "message_id": uid, "text": "График поставок согласован"}}
        return {"channelId": channel}
    if kind in {"flows.incoming_policy", "flows.node_run_result", "flows.embedded_tool_config", "flows.variable_mapping"}:
        nodes = page.locator("flows-flow-canvas g.node[data-node-id]")
        await expect(nodes.first).to_be_attached(timeout=15_000)
        ids = await nodes.evaluate_all("nodes => nodes.map(node => node.dataset.nodeId)")
        if kind == "flows.node_run_result":
            await page.locator("flows-app").evaluate(
                """(app, node) => app.dispatch('flows/run/node_completed', {
                    node_id: node, node_type: 'code', run_index: 0, duration_ms: 180,
                    result_preview: 'Заказ собран',
                    diff: [{path: 'result', value_before: null, value_after: {orders: 8}, change_type: 'added'}],
                })""", ids[-1],
            )
            return {"nodeId": ids[-1], "runIndex": 0, "selectedPath": "result"}
        if kind == "flows.variable_mapping":
            return {**_PROPS[kind], "fromNodeId": ids[0], "targetNodeId": ids[-1]}
        return {"nodeId": ids[-1], "flowId": "example_react"}
    return _PROPS.get(kind, {})


@pytest.mark.usefixtures("flows_ui", "sync_ui", "shop_ui")
@pytest.mark.parametrize("kind", _DIALOGS)
async def test_dialog(ui_page_system: Page, kind: str, auth_token_system: str, unique_id: str) -> None:
    service = kind.split(".")[0]
    if service == "platform":
        service = "shop" if kind in {"platform.catalog_product_picker", "platform.zone_editor"} else "frontend"
    host = _HOSTS[service]
    route_tag = "flow-editor-page" if service == "flows" else None
    if kind == "frontend.api_key_edit":
        host = "9004/api-keys"
        route_tag = "frontend-api-keys-page"
    if kind in {"flows.agent_skill_create", "flows.agent_skill_import"}:
        host = "9001/flows/skills"
        route_tag = "flows-agent-skills-page"
    await _inspect_dialog(
        ui_page_system, service, f"{CO}:{host}", kind, _DIALOGS[kind], auth_token_system, unique_id,
        route_tag=route_tag,
    )


@pytest.mark.parametrize("kind", _CRAWL_DIALOGS)
async def test_crawl_dialog(
    ui_page_system_admin: Page, kind: str, system_admin_page_token: str, unique_id: str,
) -> None:
    await _inspect_dialog(
        ui_page_system_admin, "frontend", f"{SYSTEM_FRONTEND}/{CRAWL_PATH}", kind, _CRAWL_DIALOGS[kind],
        system_admin_page_token, unique_id, route_tag=CRAWL_PAGE,
    )


async def _check_form_actions(page: Page, panel: Locator, service: str, kind: str) -> None:
    await expect(ui_form_submit(panel)).to_be_visible()
    await expect(panel.locator(".header-buttons platform-icon[name=save]")).to_have_count(0)
    await page.set_viewport_size({"width": 320, "height": 640})
    await page.evaluate("""() => {
        const root = document.documentElement;
        root.style.fontSize = '125%';
        root.removeAttribute('data-platform-theme-lock');
        root.setAttribute('data-theme', 'dark');
    }""")
    await page.evaluate("document.fonts.ready")
    for mode in ("large", "contrast"):
        if mode == "contrast":
            await page.emulate_media(forced_colors="active", reduced_motion="reduce")
            await panel.locator(".form-footer platform-button button").first.focus()
        await capture_dialog(page, service, kind, mode)
        await expect(ui_form_submit(panel)).to_be_visible()
        content = panel.locator(".modal-content").first
        assert await content.evaluate("el => el.clientHeight >= 60"), mode
        areas = [content]
        if kind == "sync.channel_edit":
            areas.extend(await panel.locator(".invite-url-text").all())
        for area in areas:
            assert await area.evaluate("el => el.scrollWidth <= el.clientWidth + 2"), (mode, area)
        for button in await panel.locator(".form-footer platform-button button").all():
            rect = await button.bounding_box()
            assert rect and 0 <= rect["x"] and rect["x"] + rect["width"] <= 321, (mode, rect)
            assert 0 <= rect["y"] and rect["y"] + rect["height"] <= 641, (mode, rect)
            assert await button.evaluate("""el => {
                const host = el.getRootNode().host;
                return el.scrollWidth <= el.clientWidth + 1 && el.offsetWidth >= host.clientWidth - 1;
            }"""), mode


async def _inspect_dialog(
    page: Page, service: str, url: str, kind: str, tag: str, token: str, unique_id: str, *, route_tag: str | None,
) -> None:
    sheet = tag.endswith("-sheet")
    incoming = kind == "sync.call_incoming"
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    await page.emulate_media(reduced_motion="reduce")
    await page.set_viewport_size(VIEWPORTS["mobile" if sheet else "desktop"])
    response = await page.goto(url, wait_until="domcontentloaded")
    assert response and response.ok
    app = page.locator(f"{service}-app")
    await app.locator("platform-modal-stack").first.wait_for(state="attached", timeout=20_000)
    if route_tag:
        # The route module registers its modals after the application shell has mounted.
        await app.locator(route_tag).first.wait_for(state="visible", timeout=20_000)
    await page.wait_for_load_state("networkidle", timeout=20_000)
    props = await _examples(page, kind, await page.evaluate("location.origin"), token, unique_id)
    await app.evaluate(
        """(app, {kind, props, sheet}) => {
            if (kind === 'platform.catalog_product_picker') props.onPick = () => {};
            if (kind === 'platform.user_info') props.userId = window.__PLATFORM_BUS__.getState().auth.user.user_id;
            if (kind === 'flows.code_examples') props.onInsert = () => {};
            if (kind === 'wiki.public_tree') props.onSelect = () => {};
            if (sheet) app.openBottomSheet(kind, props);
            else app.openModal(kind, props);
        }""",
        {"kind": kind, "props": props, "sheet": sheet},
    )
    dialog = page.locator(tag).first
    panel = dialog.locator(".panel" if sheet else ".card" if incoming else ".modal").first
    await expect(panel).to_be_visible(timeout=5_000)
    if kind == "flows.browser_preview":
        preview = panel.frame_locator("iframe.browser-preview-frame")
        await expect(preview.locator("flows-agent-skills-list .list")).to_be_visible(timeout=20_000)
    await panel.locator("platform-empty-state[loading]:visible, platform-spinner:visible").first.wait_for(
        state="hidden", timeout=12_000,
    )
    if kind == "platform.work_item":
        await expect(panel.locator("platform-work-item-detail .title-block platform-field")).to_be_visible()
    if kind == "platform.zone_editor":
        await panel.locator("platform-map .pm-loading").wait_for(state="hidden", timeout=15_000)
    if kind == "office.workspace_picker":
        await expect(panel.get_by_role("menuitemradio", checked=True)).to_be_visible()
    if kind == "networkle.share":
        await expect(panel.locator(".grant-role").first).to_have_text("Владелец")
    for icon in await panel.locator(".header-buttons platform-icon[name]:visible").all():
        await expect(icon.locator("svg")).to_be_visible(timeout=10_000)
    issues: list[str] = []
    for size in (("mobile",) if sheet else ("desktop", "mobile")):
        await page.set_viewport_size(VIEWPORTS[size])
        await page.evaluate("document.fonts.ready")
        await panel.evaluate("""async p => {
            await Promise.all(p.getAnimations().filter(a => a.effect.getTiming().iterations === 1)
                .map(a => a.finished.catch(() => undefined)));
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }""")
        if kind == "platform.calendar":
            view = ".day-timeline:not([role=status])" if size == "mobile" else ".day-timeline:not([role=status]), .week-grid, .month-grid"
            await expect(panel.locator(view).first).to_be_visible(timeout=15_000)
            toolbar = panel.locator(".calendar-main .toolbar")
            assert await toolbar.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        if kind == "platform.zone_editor" and size == "mobile":
            addresses = panel.locator("platform-map .pm-panel")
            await expect(addresses).to_have_class(re.compile(r"\bcollapsed\b"))
            await addresses.locator(".collapse-btn").click()
            await expect(addresses.locator("[data-action=panel-collapse]")).to_be_visible()
            await addresses.locator("[data-action=panel-collapse]").click()
            await expect(addresses).to_have_class(re.compile(r"\bcollapsed\b"))
        if kind == "frontend.crawl_url_detail":
            tabs = panel.get_by_role("tab")
            await expect(tabs).to_have_count(5)
            for index, selector in enumerate((
                ".meta-grid", "crawl-report-structural-panel", "crawl-report-filter-metadata-panel",
                ".markdown-preview", ".markdown-preview",
            )):
                await tabs.nth(index).click()
                await expect(tabs.nth(index)).to_have_attribute("aria-selected", "true")
                await expect(panel.locator(selector).first).to_be_visible()
                if index:
                    await capture_dialog(page, service, f"{kind}_tab_{index}", size)
            await tabs.first.click()
        await capture_dialog(page, service, kind, size)
        if size == "mobile" and kind == "flows.variables":
            variable_panel = await panel.bounding_box()
            assert variable_panel and variable_panel["width"] >= VIEWPORTS[size]["width"] - 2
        if size == "mobile" and kind == "flows.api_console":
            nav = await panel.locator(".api-nav").bounding_box()
            main = await panel.locator(".api-main").bounding_box()
            assert nav and main and nav["y"] + nav["height"] <= main["y"]
        if size == "mobile" and kind == "flows.mcp_servers":
            search = await panel.locator("platform-modal-search-field").first.bounding_box()
            add = await panel.locator(".header-buttons platform-button").first.bounding_box()
            assert search and add and search["y"] >= add["y"] + add["height"]
        if size == "mobile" and kind == "flows.code_examples":
            preview_box = await panel.locator(".examples-code-preview").bounding_box()
            assert preview_box and preview_box["height"] > 80
            assert 0 <= preview_box["x"] and preview_box["x"] + preview_box["width"] <= VIEWPORTS[size]["width"]
        launcher = app.locator("flow-ui-drawer .launcher:visible").first
        if not incoming and await launcher.count() and await launcher.evaluate("""el => {
            const r = el.getBoundingClientRect();
            const hit = el.getRootNode().elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return hit && el.contains(hit);
        }"""):
            issues.append(f"{size} assistant above dialog")
        bounds = await panel.bounding_box()
        assert bounds
        if bounds["x"] < -1 or bounds["x"] + bounds["width"] > VIEWPORTS[size]["width"] + 1:
            issues.append(f"{size} width {bounds}")
        if bounds["y"] < -1 or bounds["y"] + bounds["height"] > VIEWPORTS[size]["height"] + 1:
            issues.append(f"{size} height {bounds}")
        heading = panel.locator(".heading" if sheet else ".head" if incoming else ".modal-title").first
        await expect(heading).to_have_text(re.compile(r"\S"), timeout=2_000)
        content = panel.locator(".body" if sheet else ".actions" if incoming else ".modal-content").first
        await expect(content).to_be_visible(timeout=2_000)
        if await content.evaluate("el => el.scrollWidth > el.clientWidth + 2"):
            issues.append(f"{size} horizontal scroll")
    if kind in {
        "flows.agent_skill_create",
        "flows.branch_create",
        "frontend.namespace_create",
        "geo.address_editor",
        "geo.region_editor",
        "networkle.activity_task_create",
        "office.catalog_create",
        "office.document_rename",
        "platform.company_create",
        "rag.namespace_create",
        "stock.product",
        "stock.valuation_revalue",
        "sync.channel_create",
        "sync.channel_edit",
        "worktracker.board_create",
        "worktracker.work_item_create",
    }:
        await _check_form_actions(page, panel, service, kind)
    if incoming:
        await page.set_viewport_size({"width": 320, "height": 640})
        await capture_dialog(page, service, kind, "320")
        for action in (panel, dialog.get_by_role("button", name="Отклонить"), dialog.get_by_role("button", name="Принять")):
            await expect(action).to_be_visible()
            rect = await action.bounding_box()
            assert rect and 0 <= rect["x"] and rect["x"] + rect["width"] <= 320, (action, rect)
    else:
        if kind in {"platform.calendar", "flows.code_docs"}:
            await page.set_viewport_size({"width": 320, "height": 640})
            selectors = (
                (".calendar-main .toolbar", ".day-timeline-scroll")
                if kind == "platform.calendar"
                else (".docs-main", ".docs-md")
            )
            for selector in selectors:
                area = panel.locator(selector)
                await expect(area).to_be_visible()
                assert await area.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), selector
            if kind == "flows.code_docs":
                assert await panel.locator(".docs-toc").evaluate("el => el.clientHeight >= 72")
        if kind == "platform.calendar":
            close = panel.locator(".toolbar-right button:has(platform-icon[name=close])")
        elif kind == "platform.mail":
            close = panel.locator(".header-actions platform-button:visible:has(platform-icon[name=close])").first
        else:
            close = panel.locator(".close-btn" if sheet else ".header-buttons button:has(platform-icon[name=close])").first
        await close.click(timeout=3_000)
        try:
            await expect(dialog).to_be_hidden(timeout=4_000)
        except AssertionError as exc:
            state = await page.locator(tag).evaluate_all(
                "els => els.map(el => ({ open: el.open, closing: el.closing }))",
            )
            exc.add_note(f"{kind} · {state} · {errors}")
            raise
    assert not issues, issues
    assert not errors, errors
