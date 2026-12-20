"""Exercise the registered tools through the guest SDK and the signed Sandbox gateway."""

import json
from base64 import b64decode, b64encode
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from io import BytesIO
from typing import Protocol
from urllib.parse import parse_qs, urlparse

import pytest
from httpx2 import AsyncClient
from openpyxl import load_workbook
from PIL import Image

from apps.crm.di import CrmDi
from apps.flows.src.flow_ui.effects import apply_capability_platform_effects
from apps.flows.src.state import ExecutionState
from apps.flows.tools.builtin_catalog import builtin_tools
from apps.flows.tools.builtin_specs import builtin_tool_ids
from apps.stock.di import StockDi
from apps.stock.models import StockLayoutPreset, StockMove, StockOperationCode, StockRemovalStrategy
from core.capabilities import CAPABILITY_LANGUAGES, CapabilityLanguage
from core.catalog.models import CatalogUom
from core.clients.google_workspace_scopes import GOOGLE_OAUTH_SERVICE_CANONICAL
from core.clients.rag_client import RagClient
from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClient
from core.context.context import require_active_company
from core.di.platform import PlatformDi
from core.docs.assistant import (
    DOCS_RAG_NAMESPACE_DESCRIPTION,
    DOCS_RAG_NAMESPACE_ID,
    docs_collection_for_language,
)
from core.files.models import FileRecord
from core.integrations.constants import COMPANY_INTEGRATION_USER_ID
from core.integrations.models import IntegrationCredential, IntegrationProvider
from core.mail.models.company_mail_connection import CompanyMailConnection
from core.types import (
    JsonObject,
    JsonValue,
    parse_json_object,
    require_json_array,
    require_json_object,
)
from core.ui_document.document import FlowUIDocument
from core.ui_document.protocol import FlowUINavigate, FlowUIRender
from core.utils.time import utcnow
from tests.core.files.corpus.manifest import POSITIVE
from tests.core.files.corpus.read_helpers import store_corpus_in_files_service
from tests.crm.analysis_helpers import note_analysis_responses
from tests.crm.memory_test_helpers import (
    SUBJECT,
    create_memory_entity,
    ensure_memory_namespace,
    upload_evidence,
)
from tests.fixtures.datasources import CustomerDatasource
from tests.fixtures.office_files import docx_bytes, docx_text, download_flow_file, xlsx_bytes
from tests.flows._a2a_v1 import A2A_HEADERS, a2a_wait_task_by_id
from tests.office.access_helpers import create_private_catalog
from tests.sandbox.guest.http_helpers import code_agent_headers, create_code_agent_flow
from tests.sandbox.publication import signed_invocation
from tests.sandbox.tool_cases import CLIENT_CALLS, GOOGLE_CALLS, GRAPH_ONLY, MAIL_CALLS
from tests.sandbox.tool_vm import PROGRAMS, ToolVm
from tests.sync.api._helpers import seed_namespace_via_repo

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.no_test_doubles,
    pytest.mark.timeout(450, func_only=True),
]


lifecycle_timeout = pytest.mark.timeout(2400, func_only=True)


@pytest.fixture(scope="module")
def published_vm() -> ToolVm:
    assert set(PROGRAMS) == set(CAPABILITY_LANGUAGES)
    assert {name for name, tool in builtin_tools().items() if not tool.listed_in_platform_tool_docs} == GRAPH_ONLY
    for prefix, cases in [
        (("local_", "flows_editor_"), CLIENT_CALLS),
        (("gdocs_", "sheets_"), GOOGLE_CALLS),
    ]:
        assert {name for name in builtin_tool_ids() if name.startswith(prefix)} == set(cases)
    return ToolVm()


class FunctionRequest(Protocol):
    @property
    def node(self) -> pytest.Item: ...


@pytest.fixture
def vm(published_vm: ToolVm, request: FunctionRequest) -> Iterator[ToolVm]:
    published_vm.observed.clear()
    yield published_vm
    for language, name, outcome in sorted(published_vm.observed):
        request.node.user_properties.append((f"sandbox.{language}.{outcome}", name))


@pytest.mark.parametrize("tool", sorted(CLIENT_CALLS))
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_guest_client_handoff(
    language: CapabilityLanguage,
    tool: str,
    sandbox_client: SandboxClient,
    system_user_id: str,
    unique_id: str,
    vm: ToolVm,
) -> None:
    arguments = CLIENT_CALLS[tool]
    reply = await vm.invoke(
        sandbox_client,
        language,
        system_user_id,
        tool,
        arguments,
        state={"client_tool_names": [tool]},
        execution_id=unique_id,
    )
    assert reply.status == "interrupted" and reply.interrupt, reply.error
    assert reply.interrupt.kind == "client_tools"
    calls = reply.interrupt.body["calls"]
    assert isinstance(calls, list) and len(calls) == 1
    call = calls[0]
    assert isinstance(call, dict) and call["name"] == tool
    assert call["tool_call_id"] == call["node_id"] == unique_id
    sent = call["arguments"]
    assert isinstance(sent, dict)
    for field, value in arguments.items():
        if field == "changes_json":
            assert field not in sent
            changes = sent["changes"]
            assert isinstance(changes, list) and len(changes) == 1
            assert isinstance(changes[0], dict) and changes[0]["op"] == "edit_page"
        else:
            assert sent[field] == value


@pytest.mark.parametrize("tool", sorted(GOOGLE_CALLS))
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_guest_workspace_auth(
    language: CapabilityLanguage,
    tool: str,
    sandbox_client: SandboxClient,
    system_user_id: str,
    unique_id: str,
    vm: ToolVm,
) -> None:
    for owner in (system_user_id, COMPANY_INTEGRATION_USER_ID):
        if (
            await IntegrationCredential.by_natural_key(
                company_id=require_active_company().company_id,
                user_id=owner,
                provider=IntegrationProvider.GOOGLE,
                service=GOOGLE_OAUTH_SERVICE_CANONICAL,
                mailbox_binding_id=None,
            )
            is not None
        ):
            pytest.fail("The OAuth interruption test requires a disconnected Workspace account")
    reply = await vm.invoke(
        sandbox_client,
        language,
        system_user_id,
        tool,
        GOOGLE_CALLS[tool],
        execution_id=unique_id,
    )
    assert reply.status == "interrupted" and reply.interrupt, reply.error
    assert reply.interrupt.kind == "oauth_required"
    body = reply.interrupt.body
    assert body["provider"] == "google" and body["service"] == "workspace"
    url = body["auth_url"]
    assert isinstance(url, str)
    query = parse_qs(urlparse(url).query)
    assert query["state"][0]
    redirect = urlparse(query["redirect_uri"][0])
    assert redirect.hostname and redirect.path.endswith("/integrations/oauth/callback")


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize(
    "tool,arguments,expected",
    [
        ("calculator", {"expression": "7 * 6"}, "Результат: 42"),
        ("state_set", {"path": "order.total", "value": 42}, {"path": "order.total", "value": 42}),
        ("finish", {"answer": "  Done  "}, "Done"),
        (
            "final_answer",
            {"answer": " Done ", "justification": " Verified ", "confidence": 0.9},
            {"answer": "Done", "justification": "Verified", "confidence": 0.9, "sources": []},
        ),
        (
            "reason",
            {"observation": "seen", "analysis": "check", "plan": "read", "next_action": "proceed"},
            "Рассуждения записаны. Выполняй: proceed",
        ),
        ("wiki_parse_markdown", {"markdown": "# SDK"}, {"notice_count": 0, "notices": []}),
    ],
)
async def test_guest_result(
    language: CapabilityLanguage,
    tool: str,
    arguments: JsonObject,
    expected: JsonValue,
    sandbox_client: SandboxClient,
    system_user_id: str,
    unique_id: str,
    vm: ToolVm,
) -> None:
    reply = await vm.invoke(
        sandbox_client, language, system_user_id, tool, arguments, execution_id=unique_id
    )
    assert reply.status == "completed" and reply.error is None, reply.error
    assert reply.result == expected


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize(
    "tool,arguments,expected,kind",
    [
        (
            "ui_render",
            {"slot_id": "conversation", "blocks": [{"type": "text", "block_id": "card", "markdown": "Hi"}]},
            {"slot_id": "conversation", "block_ids": ["card"]},
            "render",
        ),
        ("ui_navigate", {"page_id": "details"}, {"page_id": "details"}, "navigate"),
    ],
)
async def test_guest_ui_effect(
    language: CapabilityLanguage, tool: str, arguments: JsonObject, expected: JsonObject, kind: str,
    sandbox_client: SandboxClient, system_user_id: str, unique_id: str, vm: ToolVm,
) -> None:
    reply = await vm.invoke(
        sandbox_client, language, system_user_id, tool, arguments, execution_id=unique_id
    )
    assert reply.status == "completed" and reply.error is None, reply.error
    assert reply.result == expected
    [envelope] = reply.platform_effects
    assert envelope.origin.capability_name == f"tools.{tool}"
    assert envelope.origin.source_tool_call_id == unique_id
    assert envelope.origin.flow_id == unique_id
    assert envelope.effect.kind == kind
    event_type = FlowUIRender if kind == "render" else FlowUINavigate
    assert envelope.effect == event_type.model_validate(arguments)
    _, context = signed_invocation(
        system_user_id, unique_id, [f"tools.{tool}"], tool_call_id=unique_id
    )
    state = ExecutionState(
        task_id=context.task_id, context_id=context.context_id, user_id=system_user_id, session_id=context.session_id,
    )
    interface = FlowUIDocument.model_validate({
        "start_page_id": "main",
        "pages": [
            {"page_id": "main", "blocks": [{"type": "conversation", "block_id": "chat"}]},
            {"page_id": "details", "blocks": []},
        ],
    })
    apply_capability_platform_effects(
        state, reply.platform_effects, context=context, manifest=await sandbox_client.manifest(), interface=interface,
    )
    assert state.drain_ui_events() == [envelope.effect]


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_guest_ask_user(
    language: CapabilityLanguage,
    sandbox_client: SandboxClient,
    system_user_id: str,
    unique_id: str,
    vm: ToolVm,
) -> None:
    reply = await vm.invoke(
        sandbox_client,
        language,
        system_user_id,
        "ask_user",
        {"question": unique_id},
        execution_id=unique_id,
    )
    assert reply.status == "interrupted" and reply.interrupt, reply.error
    assert reply.interrupt.kind == "user_message" and reply.interrupt.body["question"] == unique_id


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize(
    "tool,field",
    [
        ("flows_list", "items"),
        ("work_queue_list", "items"),
        ("work_board_list", "items"),
        ("work_item_list", "items"),
        ("work_item_list_mine", "items"),
        ("wiki_list_tree", "items"),
        ("wiki_list_namespaces", "items"),
        ("crm_list_entity_types", "blocks"),
        ("crm_list_activity_tasks", "items"),
        ("crm_list_suggests", "items"),
        ("crm_knowledge_import_status", "items"),
        ("stock_products_list", "items"),
        ("stock_locations_list", "items"),
        ("stock_quants_list", "items"),
        ("stock_transfers_list", "items"),
        ("stock_valuation_layers_list", "items"),
        ("wiki_list_deleted", "items"),
        ("sync_list_channels", "items"),
        ("mail_list_bindings", "items"),
        ("list_files", "items"),
        ("documents_list_deleted", "items"),
        ("list_scheduled_tasks", "items"),
    ],
)
async def test_guest_domain_list(
    language: CapabilityLanguage,
    tool: str,
    field: str,
    sandbox_client: SandboxClient,
    system_user_id: str,
    unique_id: str,
    vm: ToolVm,
) -> None:
    reply = await vm.invoke(
        sandbox_client, language, system_user_id, tool, {}, execution_id=unique_id
    )
    assert reply.status == "completed" and reply.error is None, reply.error
    assert isinstance(reply.result, dict)
    rows = reply.result[field]
    assert isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
    if tool == "flows_list":
        for row in rows:
            assert isinstance(row, dict)
            assert set(row) == {"flow_id", "name", "version", "description"}
    if tool == "work_item_list_mine":
        assert reply.result["assignee_user_id"] == system_user_id


@dataclass(frozen=True, slots=True)
class ToolSession:
    vm: ToolVm
    client: SandboxClient
    language: CapabilityLanguage
    user_id: str
    key: str
    namespace: str | None = None

    async def result(
        self, tool: str, args: JsonObject, *, state: JsonObject | None = None
    ) -> JsonValue:
        reply = await self.vm.invoke(
            self.client, self.language, self.user_id, tool, args, state=state, session_key=self.key,
            namespace=self.namespace,
        )
        assert reply.status == "completed" and reply.error is None, (tool, reply.error)
        return reply.result

    async def __call__(
        self, tool: str, args: JsonObject, *, state: JsonObject | None = None
    ) -> JsonObject:
        value = await self.result(tool, args, state=state)
        assert isinstance(value, dict), tool
        return value


@pytest.fixture
def call(
    language: CapabilityLanguage,
    sandbox_client: SandboxClient,
    system_user_id: str,
    unique_id: str,
    vm: ToolVm,
) -> ToolSession:
    return ToolSession(vm, sandbox_client, language, system_user_id, unique_id)


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.no_test_doubles(allow_mock_llm=True)
@pytest.mark.real_taskiq
@lifecycle_timeout
async def test_guest_assistant(
    call: ToolSession, flows_client_http: AsyncClient, auth_headers_system: dict[str, str],
    mock_llm_redis: Callable[[Sequence[object]], Awaitable[None]],
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    created = await call("flows_create_assistant", {
        "name": f"Shipping {call.key}", "instructions": "Check the shipment status.",
    })
    flow_id = created["flow_id"]
    assert isinstance(flow_id, str) and flow_id and created["version"]
    try:
        instructions = f"Confirm shipment {call.key}."
        revised = await call("flows_revise_assistant", {
            "flow_id": flow_id, "version": created["version"], "instructions": instructions,
        })
        assert revised["flow_id"] == flow_id and revised["version"] != created["version"]
        answer = f"Shipped {call.key}"
        await mock_llm_redis([{"type": "text", "content": answer}])
        trial = await call("flows_run_assistant", {
            "flow_id": flow_id, "version": revised["version"], "message": "Has it shipped?",
        })
        assert trial["flow_id"] == flow_id and trial["version"] == revised["version"]
        task_id = trial["task_id"]
        assert isinstance(task_id, str) and task_id
        task = await a2a_wait_task_by_id(
            flows_client_http, {**auth_headers_system, **A2A_HEADERS},
            flow_id=flow_id, task_id=task_id, poll_seconds=180,
        )
        assert task["contextId"] == trial["context_id"] and answer in str(task)
        requests = await mock_llm_capture()
        assert any(instructions in str(request["messages"]) for request in requests)
    finally:
        deleted = await flows_client_http.delete(f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system)
        _ = deleted.raise_for_status()


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.no_test_doubles(allow_mock_llm=True)
@pytest.mark.parametrize("tool,field", [("format_text_markdown", "markdown"), ("summarize_text", "summary")])
async def test_guest_text_transform(
    call: ToolSession, tool: str, field: str,
    mock_llm_redis: Callable[[Sequence[object]], Awaitable[None]],
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    source = f"Order {call.key} was delivered."
    expected = f"**Delivered** {call.key}"
    await mock_llm_redis([{"type": "text", "content": expected}])
    assert (await call(tool, {"text": source}))[field] == expected
    (request,) = await mock_llm_capture()
    assert source in str(request["messages"])


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_handoff(call: ToolSession) -> None:
    transfer: JsonObject = {
        "target_flow_id": f"child_{call.key}", "target_branch_id": "main",
        "reason": "Check order", "variables": {"order": call.key},
    }
    reply = await call.vm.invoke(
        call.client, call.language, call.user_id, "handoff_to_flow", transfer,
        state={"variables": {"private": "parent"}}, session_key=call.key,
    )
    assert reply.status == "interrupted" and reply.interrupt, reply.error
    assert reply.interrupt.kind == "handoff"
    for key, expected in transfer.items():
        assert reply.interrupt.body[key] == expected


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_guest_handback(call: ToolSession) -> None:
    reply = await call.vm.invoke(
        call.client, call.language, call.user_id, "handback_to_parent",
        {"response": "Confirmed", "variables": {"order": call.key}},
        state={"variables": {"existing": 1}}, session_key=call.key,
    )
    assert reply.status == "completed" and reply.error is None, reply.error
    assert reply.result == reply.state["response"] == "Confirmed"
    assert reply.state["variables"] == {"existing": 1, "order": call.key}


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_datasource(call: ToolSession, customer_datasource: CustomerDatasource) -> None:
    db = customer_datasource
    source: JsonObject = {"datasource_id": db.datasource_id}
    tables = (await call("db_schema", source))["tables"]
    assert isinstance(tables, list)
    assert any(isinstance(t, dict) and t["table_name"] == db.qualified_table for t in tables)

    inserted: JsonObject = {"id": db.seed_id + 1, "name": f"sdk-{call.key}"}
    result = await call("db_execute", {**source, "sql": db.insert_sql, "params": inserted})
    assert result["rowcount"] == 1
    for row in ({"id": db.seed_id, "name": db.seed_name}, inserted):
        rows = await call("db_query", {
            **source, "sql": db.query_by_id_sql, "params": {"id": row["id"]},
        })
        assert rows["rows"] == [row]


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_team_lookup(call: ToolSession) -> None:
    members = (await call("team_list_members", {}))["items"]
    assert isinstance(members, list)
    (member,) = [
        row for row in members if isinstance(row, dict) and row["user_id"] == call.user_id
    ]
    query = member.get("email") or member["name"]
    assert isinstance(query, str) and query
    result = await call("team_resolve_user", {"query": query, "limit": 10})
    matches = result["matches"]
    assert isinstance(matches, list) and result["match_count"] == len(matches)
    assert any(isinstance(row, dict) and row["user_id"] == call.user_id for row in matches)


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_documentation(call: ToolSession) -> None:
    client = RagClient(ServiceClient())
    collection = docs_collection_for_language("ru")
    title = f"Публикация функции sdk{call.key}"
    url = f"https://docs.example.invalid/sandbox/{call.key}"
    _ = await client.create_namespace(DOCS_RAG_NAMESPACE_ID, DOCS_RAG_NAMESPACE_DESCRIPTION)
    _ = await client.ingest_text(
        DOCS_RAG_NAMESPACE_ID, f"{title}. После сборки сохраните program_id.",
        document_name=title, document_id=call.key,
        metadata={"collection_id": collection, "source_url": url, "page_title": title},
    )
    try:
        for tool in ("docs_search", "docs_prepare_context"):
            data = await call(tool, {"query": title, "language": "ru", "limit": 3})
            assert data["namespace_id"] == DOCS_RAG_NAMESPACE_ID and data["collection_id"] == collection
            assert data["query"] == title and data["language"] == "ru"
            results = data["results"]
            assert isinstance(results, list) and 0 < len(results) <= 3
            assert any(
                isinstance(row, dict) and row["url"] == url and row["title"] == title
                and row["document_id"] == call.key for row in results
            ), results
            context = data["prompt_context"]
            assert isinstance(context, str) and title in context and "program_id" in context
            assert url in str(data["prompt_links"])
    finally:
        _ = await client.delete_namespace_document(DOCS_RAG_NAMESPACE_ID, call.key)


@pytest.mark.network
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize("tool,field", [("browser_page_markdown", "markdown"), ("browser_page_snapshot", "text")])
async def test_guest_browser_page(call: ToolSession, tool: str, field: str) -> None:
    result = await call(tool, {"url": "https://example.com/", "max_markdown_chars": 4096})
    content = result[field]
    assert isinstance(content, str) and "Example Domain" in content
    assert result["truncated"] is False and result["original_chars"] == len(content)


@pytest.mark.network
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize("tool,search", [
    ("browser_duckduckgo_links", {"query": "Python documentation"}),
    ("browser_duckduckgo_links_batch", {"queries": ["Python documentation", "Go documentation"]}),
])
async def test_guest_browser_links(call: ToolSession, tool: str, search: JsonObject) -> None:
    result = await call(tool, {**search, "per_query_limit": 2})
    assert result["success"] is True, result.get("error")
    urls = result["urls"]
    assert isinstance(urls, list) and urls
    for url in urls:
        assert isinstance(url, str)
        parsed = urlparse(url)
        assert parsed.scheme in ("http", "https") and parsed.hostname


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize("tool,options", [
    ("runet_search", {}),
    ("web_search", {"providers": ["runet"]}),
    ("index_search", {"search_index_ids": ["runet"]}),
])
@pytest.mark.usefixtures("search_worker_prerequisites")
async def test_guest_runet(call: ToolSession, tool: str, options: JsonObject) -> None:
    client = RagClient(ServiceClient())
    query = f"Техническая документация sdk{call.key}"
    url = f"https://runet.test/{call.key}"
    namespace = "runet:platform"
    _ = await client.ingest_text(
        namespace, query, document_id=call.key, document_name=f"{call.key}.md",
        metadata={"collection_id": "runet", "source_url": url, "page_title": query},
    )
    try:
        result = await call(tool, {**options, "query": query, "limit": 3})
    finally:
        _ = await client.delete_namespace_document(namespace, call.key)
    assert result["query"] == query
    providers = result["providers"]
    assert isinstance(providers, dict)
    index = providers["index"]
    assert isinstance(index, dict) and index["ok"] is True and index["skipped"] is False
    rows = result["results"]
    assert isinstance(rows, list) and 0 < len(rows) <= 3
    assert any(isinstance(row, dict) and row["url"] == url for row in rows), rows
    for row in rows:
        assert isinstance(row, dict) and row["url"] and row["title"]


@pytest.mark.network
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_legal_search(call: ToolSession) -> None:
    catalog = await call("pravo_catalog_search", {"keyword": "образование", "page": 1})
    items = catalog["items"]
    assert isinstance(items, list) and items and len(items) == catalog["count"]
    act = items[0]
    assert isinstance(act, dict) and act["document_hash"] and act["title"]
    namespace = f"ips_{call.key}"
    _ = await call("rag_create_namespace", {"name": namespace, "description": "Legal search"})
    args: JsonObject = {
        "namespace_id": namespace, "collection_id": "acts", "document_ref": act["document_hash"],
        "query": act["title"], "limit": 3,
    }
    for ingested in (True, False):
        found = await call("pravo_document_rag_search", args)
        assert found["document_ingested"] is ingested
        assert found["pravo_document_hash"] == act["document_hash"]
        results = found["results"]
        assert isinstance(results, list) and results and isinstance(results[0], dict)
        assert results[0]["content"]


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_knowledge_search(call: ToolSession) -> None:
    name = f"sdk_{call.key}"
    namespace = await call("rag_create_namespace", {"name": name, "description": "Guest SDK"})
    assert namespace["name"] == name
    scope: JsonObject = {"namespace_id": name, "collection_id": "guest"}
    marker = f"shipment {call.key}"
    stored = await call("rag_add_text", {
        **scope, "document_name": "shipment.txt", "text": f"Tracking reference for {marker}.",
    })
    assert stored["document_id"]
    found = await call("rag_search", {**scope, "query": marker, "limit": 5})
    rows = found["results"]
    assert isinstance(rows, list) and rows and isinstance(rows[0], dict)
    assert marker in str(rows[0]["content"])


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_flow_inspection(
    call: ToolSession, flows_client_http: AsyncClient, auth_headers_system: dict[str, str]
) -> None:
    flow_id = f"inspect_{call.key}"
    headers = code_agent_headers(auth_headers_system)
    await create_code_agent_flow(
        flows_client_http, headers, flow_id=flow_id, node_id="agent", invoke_argv=["python3", "main.py"],
    )
    saved = await flows_client_http.get(f"/flows/api/v1/flows/{flow_id}", headers=headers)
    assert saved.status_code == 200, saved.text
    version = parse_json_object(saved.content)["version"]
    result = await call("flows_inspect", {"flow_id": flow_id, "version": version, "node_id": "agent"})
    assert result == {
        "flow_id": flow_id,
        "version": version,
        "entry": "agent",
        "nodes": [{"node_id": "agent", "node_type": "code_agent"}],
    }

    async def editor(tool: str, **arguments: JsonValue) -> JsonObject:
        value = await call.result(tool, {"flow_id": flow_id, **arguments})
        assert isinstance(value, str), tool
        data = parse_json_object(value, tool)
        assert data["success"] is True
        return data

    index = await editor("flows_list_nodes")
    assert index["entry"] == "agent"
    nodes = index["nodes"]
    assert isinstance(nodes, list) and len(nodes) == 1 and isinstance(nodes[0], dict)
    assert nodes[0]["node_id"] == "agent" and "invoke_argv" not in nodes[0]
    detail = await editor("flows_get_node", node_id="agent")
    node = detail["node"]
    assert isinstance(node, dict) and node["invoke_argv"] == ["python3", "main.py"]
    context = await editor("flows_read_context", node_id="agent")
    assert context["node"] == node and context["nodes_index"] == nodes
    proposed_node = await editor(
        "flows_patch_node", node_id="agent", patch_json='{"description":"Review this node"}',
    )
    proposed_flow = await editor("flows_patch_flow", patch_json='{"name":"Review this flow"}')
    assert proposed_node["changed_fields"] == ["description"]
    assert proposed_flow["changed_fields"] == ["name"]
    for proposal in (proposed_node, proposed_flow):
        assert isinstance(proposal["pending_action_id"], str) and proposal["pending_action_id"]
    assert proposed_node["pending_action_id"] != proposed_flow["pending_action_id"]
    unchanged = await flows_client_http.get(f"/flows/api/v1/flows/{flow_id}", headers=headers)
    assert unchanged.status_code == 200
    assert parse_json_object(unchanged.content)["version"] == version


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize(
    "tool,settings,expected",
    [
        (
            "schedule_one_time_task",
            {"run_at": "2099-01-01T00:10:00.123456+05:45"},
            {"run_at": "2098-12-31T18:25:00.123456Z"},
        ),
        (
            "schedule_cron_task",
            {"cron": "0 9 1 1 *", "timezone": "Europe/Berlin"},
            {"cron": "0 9 1 1 *", "timezone": "Europe/Berlin"},
        ),
        ("schedule_interval_task", {"interval_minutes": 1440}, {"interval_minutes": 1440}),
    ],
)
@lifecycle_timeout
async def test_guest_schedule(
    call: ToolSession, tool: str, settings: JsonObject, expected: JsonObject
) -> None:
    """Read in a different VM so the in-process copy cannot mask a change of instant."""
    created = await call(tool, {"content_type": "message", "content": call.key, **settings})
    task_id = created["schedule_task_id"]
    assert isinstance(task_id, str) and task_id
    try:
        items = (await call("list_scheduled_tasks", {}))["items"]
        assert isinstance(items, list)
        (saved,) = [
            item for item in items if isinstance(item, dict) and item["schedule_task_id"] == task_id
        ]
        assert saved["content"] == call.key
        for key, value in expected.items():
            assert saved[key] == created[key] == value
    finally:
        cancelled = await call("cancel_scheduled_task", {"schedule_task_id": task_id})
        assert cancelled == {"schedule_task_id": task_id, "cancelled": True}


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_guest_calendar_window(call: ToolSession) -> None:
    schedule = await call(
        "calendar_list",
        {"start_at": "2026-03-01T00:00:00Z", "end_at": "2026-03-02T00:00:00Z", "limit": 1},
    )
    assert schedule["source"] == "sync" and schedule["complete_calendar"] is False
    assert isinstance(schedule["limit_reached"], bool)
    items = schedule["items"]
    assert isinstance(items, list) and len(items) <= 1
    for meeting in items:
        assert isinstance(meeting, dict)
        assert set(meeting) == {"start_at", "end_at", "status", "all_day"}


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_file_lifecycle(call: ToolSession, unique_id: str) -> None:
    """Check persisted bytes across different VMs. Each VM can call only its own tool."""
    name = f"vm_{unique_id}.txt"
    created = await call(
        "create_file", {"original_name": name, "content_mode": "raw", "content": "first"}
    )
    file_id = created["file_id"]
    assert isinstance(file_id, str) and file_id
    try:
        replaced = await call(
            "replace_file", {"file_id": file_id, "content": f"{unique_id} before"}
        )
        assert replaced["file_id"] == file_id
        edited = await call(
            "edit_file",
            {"file_id": file_id, "search_text": "before", "replacement_text": "after"},
        )
        assert edited["replacements"] == 1
        read = await call("read_file", {"names": [name]}, state={"files": [replaced]})
        files = read["files"]
        assert isinstance(files, list) and len(files) == 1 and isinstance(files[0], dict)
        results = files[0]["results"]
        assert isinstance(results, list) and len(results) == 1 and isinstance(results[0], dict)
        assert f"{unique_id} after" in str(results[0]["result"])
        found = await call("glob_files", {"pattern": f"vm_{unique_id}.*"})
        items = found["items"]
        assert isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict)
        assert items[0]["file_id"] == file_id and items[0]["original_name"] == name
        for text, expected in (("before", False), ("after", True)):
            search = await call(
                "grep_files",
                {"refs": [{"file_id": file_id}], "pattern": f"{unique_id} {text}", "output": "exists"},
            )
            assert search["exists"] is expected and not search["skipped"]
    finally:
        deleted = await call("delete_file", {"file_id": file_id})
        assert deleted["deleted"] is True


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
@pytest.mark.no_test_doubles(allow_mock_llm=True)
async def test_guest_pdf_crop(
    call: ToolSession, frontend_di: PlatformDi,
    mock_llm_redis: Callable[[Sequence[object]], Awaitable[None]],
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
) -> None:
    pdf = next(entry for entry in POSITIVE if entry.relative_path == "pdf/embedded-images.pdf")
    source = await store_corpus_in_files_service(frontend_di, pdf, unique_id=call.key)
    assert source.file_id
    region: JsonObject = {
        "file_id": source.file_id, "page": 0, "x0": 0.1, "y0": 0.1, "x1": 0.8, "y1": 0.6,
    }
    result = await call("files_materialize_image_regions", {
        "sections": [{"title": "menu", "items": [
            {"name": "dish", "photo": region},
            {"name": "detail", "photo": {**region, "x1": 0.4}},
        ]}],
        "attachment_file_ids": [source.file_id], "include_bytes_b64": True,
    }, state={"files": [source.to_json_object()]})
    (section,) = require_json_array(result["sections"])
    photos = [require_json_object(require_json_object(item)["photo"])
              for item in require_json_array(require_json_object(section)["items"])]
    original, detail = photos
    assert original["file_id"] != detail["file_id"]
    for photo in photos:
        crop_id = photo["file_id"]
        assert isinstance(crop_id, str) and crop_id != source.file_id
        assert photo["already_cropped"] is True
        record = await FileRecord.get(crop_id)
        assert record and record.metadata["cropped_from"] == source.file_id
        encoded = photo["bytes_b64"]
        assert isinstance(encoded, str)
        data = b64decode(encoded, validate=True)
        assert len(data) == record.file_size
        with Image.open(BytesIO(data)) as image:
            image.verify()
    located = await call("files_locate_image_regions", {
        "sections": result["sections"], "crop_prompt_template": "Crop {name}", "include_bytes_b64": True,
    })
    assert located["sections"] == result["sections"]

    # MockLLM returns stored file references using the chat image protocol.
    await mock_llm_redis([{"type": "text", "content": photo["file_id"]} for photo in photos])
    options: JsonObject = {"model": "openai:mock-gpt-4", "include_bytes_b64": True}
    generated = await call("images_generate", {**options, "prompt": "Plate of food"})
    (first,) = require_json_array(generated["files"])
    assert isinstance(first, dict) and first["file_id"] == original["file_id"]
    assert first["bytes_b64"] == original["bytes_b64"]
    edited = await call("images_edit", {
        **options, "prompt": "Zoom in", "references": [{"file_id": first["file_id"]}],
    })
    (second,) = require_json_array(edited["files"])
    assert isinstance(second, dict) and second["file_id"] == detail["file_id"]
    assert second["bytes_b64"] == detail["bytes_b64"]
    generation, edit = await mock_llm_capture()
    assert "Plate of food" in str(generation["messages"])
    assert "Zoom in" in str(edit["messages"]) and "image/jpeg" in str(edit["messages"])


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_comparison(call: ToolSession) -> None:
    ids: list[str] = []
    try:
        for side in ("left", "right"):
            source = await call("create_file", {
                "original_name": f"{call.key}_{side}.txt", "content_mode": "raw",
                "content": f"shared line\n{side} line",
            })
            file_id = source["file_id"]
            assert isinstance(file_id, str) and file_id
            ids.append(file_id)
        comparison = await call("compare_files", {
            "left": {"file_id": ids[0]}, "right": {"file_id": ids[1]},
            "mode": "exact", "original_name": f"{call.key}_report.txt",
        })
        report = comparison["file"]
        assert isinstance(report, dict) and isinstance(report["file_id"], str)
        assert report["file_id"] not in ids
        ids.append(report["file_id"])
        assert comparison["changed"] is True and comparison["complete"] is True
        search = await call("grep_files", {
            "refs": [{"file_id": ids[2]}], "pattern": ["left line", "right line"],
        })
        matches = search["matches"]
        assert isinstance(matches, list) and len(matches) == 2 and not search["skipped"]
    finally:
        for file_id in reversed(ids):
            assert (await call("delete_file", {"file_id": file_id}))["deleted"] is True


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_wiki_lifecycle(call: ToolSession, unique_id: str, frontend_di: PlatformDi) -> None:
    """Each read observes the previous VM's write through the Wiki service."""
    title = f"Sandbox {unique_id}"
    created = await call("wiki_create_page", {"title": title, "markdown": "Initial text"})
    page_id = created["wiki_page_id"]
    assert isinstance(page_id, str) and page_id
    page: JsonObject = {"wiki_page_id": page_id}
    try:
        metadata = await call("wiki_get_page", page)
        assert metadata["can_edit"] is True
        assert isinstance(metadata["page"], dict) and metadata["page"]["title"] == title
        body = f"Updated {unique_id}"
        saved = await call(
            "wiki_update_markdown", {**page, "markdown": body, "create_revision": True}
        )
        assert saved["wiki_page_id"] == page_id
        current = await call("wiki_get_markdown", page)
        assert body in str(current["markdown"])
        properties = await call("wiki_update_properties", {**page, "is_full_width": True})
        assert properties["wiki_page_id"] == page_id
        revisions = (await call("wiki_list_revisions", page))["items"]
        assert isinstance(revisions, list) and revisions and isinstance(revisions[0], dict)
        revision_id = revisions[0]["wiki_revision_id"]
        assert isinstance(revision_id, str) and revision_id
        revision: JsonObject = {"wiki_revision_id": revision_id}
        snapshot = await call("wiki_get_revision", revision)
        assert snapshot["wiki_page_id"] == page_id
        restored = await call("wiki_restore_revision", revision)
        assert restored["wiki_page_id"] == page_id
        comment = await call("wiki_create_comment", {**page, "body_markdown": unique_id})
        comment_id = comment["wiki_comment_id"]
        assert isinstance(comment_id, str) and comment_id
        reference: JsonObject = {"wiki_comment_id": comment_id}
        try:
            comments = (await call("wiki_list_comments", page))["items"]
            assert isinstance(comments, list) and len(comments) == 1
            assert isinstance(comments[0], dict) and comments[0]["wiki_comment_id"] == comment_id
            assert comments[0]["body_markdown"] == unique_id
            resolved = await call("wiki_resolve_comment", {**reference, "resolved": True})
            assert resolved["wiki_comment_id"] == comment_id
        finally:
            assert (await call("wiki_delete_comment", reference))["deleted"] is True
        target = await seed_namespace_via_repo(
            frontend_di, require_active_company().company_id, f"wiki_guest_{unique_id}",
        )
        moved = await call("wiki_move_page_namespace", {**page, "target_namespace": target})
        call = replace(call, namespace=target)
        assert moved["wiki_page_id"] == page_id
        after = (await call("wiki_get_page", page))["page"]
        assert isinstance(after, dict) and after["namespace"] == target
    finally:
        assert (await call("wiki_delete_page", page))["deleted"] is True


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_visualization(call: ToolSession) -> None:
    title = f"Order {call.key}"
    created = await call("create_viz", {
        "kind": "flowchart", "engine": "mermaid", "title": title,
        "source": "flowchart LR\n Order --> Payment",
    })
    ids: set[str] = set()

    def track(response: JsonObject) -> str:
        file = response["file"]
        assert isinstance(file, dict)
        file_id = file["file_id"]
        assert isinstance(file_id, str) and file_id
        ids.add(file_id)
        return file_id

    try:
        first = track(created)
        title = f"Paid {call.key}"
        updated = await call(
            "update_viz", {"file_id": first, "title": title}, state={"files": created["files"]}
        )
        current = track(updated)
        assert updated["previous_file_id"] == first
        opened = await call("viz_open_file", {"file_id": current}, state={"files": updated["files"]})
        blocks = opened["blocks"]
        assert isinstance(blocks, list) and len(blocks) == 1
        block = blocks[0]
        assert isinstance(block, dict) and block["file_id"] == current and block["title"] == title
        exported = await call("export_viz", {"file_id": current, "format": "json"})
        assert track(exported) != current
        assert exported["source_file_id"] == current and exported["format"] == "json"
    finally:
        for file_id in ids:
            assert (await call("delete_file", {"file_id": file_id}))["deleted"] is True


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_table_rows(call: ToolSession) -> None:
    table = await call("tables_create", {
        "name": f"vm_{call.key}", "scope": "flow_session", "table_name": "data",
        "columns": [{"name": "product", "column_type": "text"}],
    })
    ref: JsonObject = {"file_id": table["file_id"]}
    try:
        assert (await call("tables_schema", ref)) == table["schema"]
        assert "data" in str(await call("tables_list", ref))
        target: JsonObject = {**ref, "table_name": "data"}
        insert = await call("tables_insert", {**target, "rows": [{"product": "apple"}]})
        ids = insert["row_ids"]
        assert isinstance(ids, list) and len(ids) == 1
        query: JsonObject = {**ref, "sql": "SELECT product FROM data"}
        assert (await call("tables_query", query))["rows"] == [["apple"]]
        _ = await call("tables_update", {**target, "values": {"product": "pear"}, "row_id": ids[0]})
        assert (await call("tables_query", query))["rows"] == [["pear"]]
        _ = await call("tables_delete_rows", {**target, "row_ids": ids})
        assert (await call("tables_query", query))["rows"] == []
    finally:
        assert (await call("delete_file", ref))["deleted"] is True


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_work_queue(call: ToolSession, system_user2_id: str) -> None:
    slug = f"vm_{call.key}"
    queue = await call("work_queue_create", {"name": slug, "work_queue_slug": slug})
    ref: JsonObject = {"work_queue_id": queue["work_queue_id"]}
    title = f"Updated {slug}"
    _ = await call("work_queue_update", {**ref, "name": title})
    saved = await call("work_queue_get_by_slug", {"work_queue_slug": slug})
    assert saved["work_queue_id"] == ref["work_queue_id"] and saved["name"] == title
    owner: JsonObject = {**ref, "user_id": call.user_id, "role": "owner"}
    member: JsonObject = {**ref, "user_id": system_user2_id}
    added = await call("work_queue_add_member", member)
    try:
        assert added == {**member, "role": "member"}
        members = (await call("work_queue_list_members", ref))["items"]
        assert isinstance(members, list) and len(members) == 2
        assert owner in members and added in members
    finally:
        removed = await call("work_queue_remove_member", member)
        assert removed["removed"] is True
    assert (await call("work_queue_list_members", ref))["items"] == [owner]


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_operator_task(call: ToolSession) -> None:
    slug = f"operator_{call.key}"
    queue = await call("work_queue_create", {"name": slug, "work_queue_slug": slug})
    title = f"Confirm order {call.key}"
    args: JsonObject = {"task_title": title, "question": "Confirm this order?", "assignee_queue": slug}
    response = await call.vm.invoke(
        call.client, call.language, call.user_id, "hitl_operator_task", args, execution_id=call.key,
    )
    assert response.status == "interrupted" and response.interrupt, response.error
    interrupt = response.interrupt
    assert interrupt.kind == "operator_task" and interrupt.correlation_id
    body = interrupt.body
    item: JsonObject = {"work_item_id": body["work_item_id"]}
    try:
        assert body["node_id"] == body["tool_call_id"] == body["execution_branch_id"] == call.key
        assert body["node_schedule_sequence"] == 1
        assert all(body[field] == value for field, value in args.items())
        stored = await call("work_item_get", item)
        assert stored["title"] == title and stored["kind"] == "operator_handoff"
        assert require_json_object(stored["assignment"])["work_queue_id"] == queue["work_queue_id"]
    finally:
        assert (await call("work_item_cancel", item))["state"] == "cancelled"


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_work_assignment(call: ToolSession) -> None:
    slug = f"assignment_{call.key}"
    queue = await call("work_queue_create", {"name": slug, "work_queue_slug": slug})
    created = await call("work_item_create", {
        "title": slug, "assignee_type": "queue", "assignee_queue_slug": slug,
    })
    item: JsonObject = {"work_item_id": created["work_item_id"]}
    try:
        summary = await call("work_item_mine_summary", {})
        queues = summary["work_queue_ids"]
        assert isinstance(queues, list) and queue["work_queue_id"] in queues
        claimed = await call("work_item_claim", item)
        assignment = claimed["assignment"]
        assert isinstance(assignment, dict) and assignment["claimed_by_user_id"] == call.user_id
        updated = await call("work_item_assign", {
            **item, "assignee_type": "user", "assignee_user_id": call.user_id,
        })
        assert updated["assignment"] == (await call("work_item_get", item))["assignment"]
        moved = await call("work_item_move", {**item, "item_state": "in_progress"})
        assert moved["state"] == "in_progress"
    finally:
        assert (await call("work_item_cancel", item))["state"] == "cancelled"


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_board_and_item(call: ToolSession) -> None:
    title = f"Sandbox {call.key}"
    board = await call("work_board_create", {"name": title, "namespace": f"vm-{call.key}"})
    ref: JsonObject = {"board_id": board["board_id"]}
    changed = await call("work_board_update", {**ref, "name": f"Renamed {title}"})
    assert changed["name"] == f"Renamed {title}"
    assert await call("work_board_get", ref) == changed
    created = await call("work_item_create", {
        **ref, "title": title, "namespace": board["namespace"], "assignee_type": "self",
    })
    item: JsonObject = {"work_item_id": created["work_item_id"]}
    assert created["board_id"] == board["board_id"]
    _ = await call("work_item_update", {**item, "title": f"Updated {title}"})
    saved = await call("work_item_get", item)
    assert saved["title"] == f"Updated {title}"
    _ = await call("work_item_add_comment", {**item, "text": title})
    comments = await call("work_item_list_comments", item)
    assert title in str(comments["items"])
    for first in (True, False):
        completed = await call("work_item_complete", {**item, "resolution_text": title})
        assert completed["newly_terminal"] is first
    assert (await call("work_item_list", {**item, "exclude_terminal": True}))["items"] == []


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_catalog_access(call: ToolSession, system_user2_id: str) -> None:
    catalog = await call("documents_create_catalog", {"title": call.key, "company_visible": False})
    folder: JsonObject = {"catalog_id": catalog["catalog_id"]}
    access: JsonObject = {"resource_kind": "catalog", "resource_id": catalog["catalog_id"]}
    _ = await call("documents_add_catalog_member", {**folder, "user_id": system_user2_id})
    members = (await call("documents_list_catalog_members", folder))["items"]
    assert isinstance(members, list)
    assert any(isinstance(row, dict) and row["user_id"] == system_user2_id for row in members)
    enabled = await call("documents_patch_access", {**access, "link_enabled": True, "link_permission": "viewer"})
    try:
        original = enabled["public_url"]
        assert isinstance(original, str) and "/documents/p/" in original
        rotated = (await call("documents_rotate_public_link", access))["public_url"]
        assert isinstance(rotated, str) and "/documents/p/" in rotated and rotated != original
        permissions = await call("documents_get_access", access)
        assert permissions["link_enabled"] is True and permissions["link_permission"] == "viewer"
        assert permissions.get("public_url") is None
    finally:
        _ = await call("documents_patch_access", {**access, "link_enabled": False})
    assert (await call("documents_get_access", access))["link_enabled"] is False


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_catalog_index(call: ToolSession) -> None:
    catalog = await call("documents_create_catalog", {"title": call.key, "company_visible": False})
    folder: JsonObject = {"catalog_id": catalog["catalog_id"]}
    assert (await call("documents_catalog_rag_status", folder))["enabled"] is False
    index = await call("documents_catalog_rag_enable", folder)
    try:
        status = await call("documents_catalog_rag_status", folder)
        assert status["enabled"] is True and status["rag_namespace_id"]
        assert status["rag_namespace_id"] == index["rag_namespace_id"]
        assert (await call("documents_catalog_rag_rebuild", folder))["enqueued_documents"] == 0
    finally:
        assert (await call("documents_catalog_rag_disable", folder))["success"] is True
    assert (await call("documents_catalog_rag_status", folder))["enabled"] is False


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize("extension", ["docx", "xlsx"])
@pytest.mark.usefixtures("frontend_service")
@lifecycle_timeout
async def test_guest_office_edits(
    call: ToolSession, extension: str, flows_client_http: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    call = replace(call, namespace="default")
    headers = {**auth_headers_system, "X-Platform-Namespace": "default"}
    name = f"{call.key}.{extension}"
    data = docx_bytes("Order {{ order }}") if extension == "docx" else xlsx_bytes()
    source = await call("create_file", {
        "original_name": name, "content_mode": "base64", "content": b64encode(data).decode(),
    })
    file_id = source["file_id"]
    assert isinstance(file_id, str) and file_id
    ref: JsonObject = {"file_id": file_id}
    state: JsonObject = {"files": [source]}
    if extension == "docx":
        rendered = await call("fill_docx_template", {
            "file_name": name, "variables": {"order": call.key},
            "output_original_name": f"order_{call.key}.docx", "strict": True,
        }, state=state)
        output_id = rendered["file_id"]
        assert isinstance(output_id, str) and output_id and output_id != file_id
        try:
            filled = await download_flow_file(flows_client_http, headers, output_id)
            assert docx_text(filled) == f"Order {call.key}"
        finally:
            _ = await call("delete_file", {"file_id": output_id})
    opened = await call("documents_open_file", ref, state=state)
    document = opened["document"]
    assert isinstance(document, dict) and document["file_id"] == file_id and document["editor_url"]
    state["files"] = [opened["file"]]
    try:
        if extension == "docx":
            changed = await call("documents_replace_text", {
                **ref, "find": "{{ order }}", "replace": call.key, "match_case": True,
            }, state=state)
            mutation = changed["mutation"]
            assert isinstance(mutation, dict) and mutation["changed_count"] == 1
            _ = await call("documents_append_text", {**ref, "text": "Paid"}, state={"files": [changed["file"]]})
        else:
            _ = await call("documents_update_cells", {
                **ref, "sheet": "Sheet1", "cells": {"A1": call.key, "C3": 42},
            }, state=state)
        stored = await download_flow_file(flows_client_http, headers, file_id)
        if extension == "docx":
            assert docx_text(stored).splitlines() == [f"Order {call.key}", "Paid"]
        else:
            sheet = load_workbook(BytesIO(stored))["Sheet1"]
            assert [sheet[cell].value for cell in ("A1", "B2", "C3")] == [call.key, "keep", 42]
    finally:
        _ = await call("documents_delete", ref)
        _ = await call("documents_permanent_delete", ref)


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_document_versions(call: ToolSession) -> None:
    title = f"Sandbox {call.key}"
    catalog = await call("documents_create_catalog", {"title": title, "company_visible": False})
    folder: JsonObject = {"catalog_id": catalog["catalog_id"]}
    renamed = await call("documents_update_catalog", {**folder, "title": f"Updated {title}"})
    assert renamed["title"] == f"Updated {title}"
    document = await call("documents_create_empty", {**folder, "title": title, "document_type": "word"})
    file_id = document["file_id"]
    assert isinstance(file_id, str) and file_id
    ref: JsonObject = {"file_id": file_id}
    _ = await call("documents_rename", {**ref, "title": f"Renamed {title}"})
    assert f"Renamed {title}" in str(await call("documents_list_catalog", folder))
    assert file_id in str(await call("documents_get_link", ref))
    target = await call("documents_create_catalog", {"title": f"Archive {call.key}", "company_visible": False})
    archive: JsonObject = {"catalog_id": target["catalog_id"]}
    copied = await call("documents_copy", {**ref, **archive, "title": f"Copy {call.key}"})
    copy_id = copied["file_id"]
    assert isinstance(copy_id, str) and copy_id != file_id
    copy_ref: JsonObject = {"file_id": copy_id}
    try:
        moved = await call("documents_move", {**copy_ref, **folder})
        assert moved["catalog_id"] == folder["catalog_id"]
        assert copy_id not in str(await call("documents_list_catalog", archive))
        found = await call("documents_find", {**folder, "query": call.key, "mode": "lexical"})
        assert copy_id in str(found)
    finally:
        _ = await call("documents_delete", copy_ref)
        _ = await call("documents_permanent_delete", copy_ref)
    _ = await call("documents_delete", ref)
    assert file_id in str(await call("documents_list_deleted", {}))
    _ = await call("documents_restore", ref)
    assert file_id in str(await call("documents_list_catalog", folder))
    _ = await call("documents_delete", ref)
    _ = await call("documents_permanent_delete", ref)
    assert file_id not in str(await call("documents_list_deleted", {}))


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_sync_thread(call: ToolSession, system_user2_id: str) -> None:
    name = f"Sandbox {call.key}"
    channel = await call("sync_create_channel", {
        "type": "topic", "name": name, "namespace": "default", "is_private": True,
    })
    ref: JsonObject = {"channel_id": channel["channel_id"]}
    _ = await call("sync_update_channel", {**ref, "name": f"Updated {name}"})
    assert f"Updated {name}" in str(await call("sync_list_channels", {}))
    _ = await call("sync_add_channel_member", {**ref, "user_id": system_user2_id})
    members = await call("sync_list_channel_members", ref)
    assert call.user_id in str(members) and system_user2_id in str(members)
    _ = await call("sync_channel_notification_settings", {**ref, "notifications_muted": True})
    msg = await call("sync_send_message", {**ref, "text": name})
    message: JsonObject = {**ref, "message_id": msg["message_id"]}
    try:
        _ = await call("sync_edit_message", {**message, "text": f"Edited {name}"})
        assert f"Edited {name}" in str(await call("sync_list_messages", ref))
        _ = await call("sync_react_message", {**message, "emoji": "👍"})
        _ = await call("sync_mark_message_read", message)
        thread = await call("sync_create_thread", {**ref, "root_message_id": msg["message_id"], "title": name})
        key: JsonObject = {"thread_id": thread["thread_id"]}
        assert name in str(await call("sync_get_thread", key))
        assert name in str(await call("sync_list_threads", ref))
        reply = await call("sync_send_message", {**ref, **key, "text": f"Reply {name}"})
        try:
            assert f"Reply {name}" in str(await call("sync_list_thread_messages", {**ref, **key}))
            _ = await call("sync_mark_channel_read", ref)
        finally:
            _ = await call("sync_delete_message", {**ref, "message_id": reply["message_id"]})
    finally:
        _ = await call("sync_delete_message", message)


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_stock_receipt(call: ToolSession, stock_di: StockDi) -> None:
    company = require_active_company().company_id
    _ = await stock_di.company_init_service.init_company_stock(company_id=company)
    warehouse = await stock_di.warehouse_service.create_warehouse(
        company_id=company, code=f"WH{call.key[:8]}", name=f"Guest {call.key}",
        owner_user_id=call.user_id, layout_preset=StockLayoutPreset.SIMPLE,
        removal_strategy=StockRemovalStrategy.FIFO,
    )
    units = await CatalogUom.objects.filter(company_id=company, name="Units").first()
    assert units is not None
    operations = await stock_di.warehouse_service.list_operation_types(
        company_id=company, warehouse_id=warehouse.warehouse_id,
    )
    incoming = next(op for op in operations if op.code == StockOperationCode.INCOMING)
    barcode = f"SDK{call.key}"
    product = await call("stock_products_create", {
        "name": f"Part {call.key}", "sku": barcode, "barcodes": [barcode],
        "uom_id": units.uom_id, "valuation_method": "average",
    })
    product_id = product["product_id"]
    assert isinstance(product_id, str) and product_id
    resolved = await call("stock_barcode_resolve", {"barcode": barcode})
    assert resolved["entity_id"] == product_id
    receipt: JsonObject = {
        "warehouse_id": warehouse.warehouse_id, "operation_type_id": incoming.operation_type_id,
        "moves": [{"product_id": product_id, "product_qty": "3", "uom_id": units.uom_id, "unit_price": "7"}],
    }
    cancelled = await call("stock_transfers_create", receipt)
    cancelled_ref: JsonObject = {"transfer_id": cancelled["transfer_id"]}
    assert (await call("stock_transfers_cancel", cancelled_ref))["state"] == "cancel"
    transfer = await call("stock_transfers_create", receipt)
    assert transfer["transfer_id"] != cancelled["transfer_id"]
    transfer_id = transfer["transfer_id"]
    assert isinstance(transfer_id, str)
    (move,) = await StockMove.list_for_transfer_by_created_at_asc(company, transfer_id)
    decision = await call("stock_move_apply_decision", {
        "move_id": move.move_id, "location_id": move.location_dest_id,
    })
    assert decision["status"] == "applied" and decision["move_id"] == move.move_id
    assert decision["chosen_location_id"] == move.location_dest_id
    ref: JsonObject = {"transfer_id": transfer_id}
    for step in ("stock_transfers_confirm", "stock_transfers_assign"):
        assert (await call(step, ref))["transfer_id"] == transfer["transfer_id"]
    assert (await call("stock_transfers_validate", ref))["state"] == "done"
    location: JsonObject = {"warehouse_id": warehouse.warehouse_id}
    valuation = await call("stock_valuation_product_value", {**location, "product_id": product_id})
    assert Decimal(str(valuation["quantity"])) == 3
    assert Decimal(str(valuation["value"])) == 21
    quants = (await call("stock_warehouse_pulse", location))["quants"]
    assert isinstance(quants, list)
    assert any(isinstance(q, dict) and q["product_id"] == product_id for q in quants)


@pytest.fixture
async def memory_bank(call: ToolSession, crm_client_http: AsyncClient, auth_headers_system: dict[str, str]) -> str:
    ns = f"memsdk-{call.key}"
    await ensure_memory_namespace(crm_client_http, auth_headers_system, ns)
    return ns


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_crm_summaries(call: ToolSession, memory_bank: str) -> None:
    day = "2024-02-29"
    daily = await call("crm_daily_summary", {"namespace": memory_bank, "date": day})
    data = daily["response"]
    assert isinstance(data, dict) and data["date"] == day and data["namespace"] == memory_bank
    assert data["entities"] == [] and data["stale"] is False and day in str(data["summary"])
    dates: JsonObject = {"namespace": memory_bank, "date_from": day, "date_to": "2024-03-01"}
    period = (await call("crm_period_summary", dates))["response"]
    assert isinstance(period, dict) and period["period_truncated"] is False
    assert period["stale"] is True and period["revalidating"] is True
    for key, value in dates.items():
        assert period[key] == value


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_crm_suggestions(
    call: ToolSession, memory_bank: str, crm_di: CrmDi, crm_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
) -> None:
    async def entity(kind: str, name: str) -> str:
        return await create_memory_entity(
            crm_client_http, auth_headers_system, namespace=memory_bank,
            entity_type=kind, name=name, description=f"{name} {call.key}",
        )

    note = await entity("note", "Terms")
    original = await entity("observation", "10 days")
    for tool, expected in (("crm_resolve_suggest", "resolved"), ("crm_dismiss_suggest", "dismissed")):
        revision = await entity("observation", f"Revised {expected}")
        suggestion = await crm_di.suggest_service.create_memory_contradiction_suggest(
            namespace=memory_bank, superseding_observation_id=revision,
            superseded_observation_id=original, note_id=note,
        )
        assert suggestion is not None and suggestion.status == "pending"
        args: JsonObject = {"namespace": memory_bank, "suggest_id": suggestion.suggest_id}
        result = (await call(tool, args))["suggest"]
        assert isinstance(result, dict) and result["suggest_id"] == suggestion.suggest_id
        assert result["status"] == expected
        stored = await crm_di.suggest_service.get_suggest(suggestion.suggest_id, namespace=memory_bank)
        assert stored is not None and stored.status == expected


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
@pytest.mark.real_taskiq
@pytest.mark.no_test_doubles(allow_mock_llm=True)
async def test_guest_crm_memory(
    mock_llm_redis: Callable[[Sequence[object]], Awaitable[None]],
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
    call: ToolSession, memory_bank: str, office_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
) -> None:
    catalog = await create_private_catalog(office_client_http, auth_headers_system, call.key)
    text = f"Payment for order {call.key} is due in ten days."
    source = await upload_evidence(office_client_http, auth_headers_system, catalog, "terms", text)
    args: JsonObject = {"namespace": memory_bank, "selections": [source]}
    preview = await call("crm_memory_import", args)
    assert preview["committed"] is False and preview["preview_digest"]
    saved = await call("crm_memory_import", {**args, "preview_digest": preview["preview_digest"]})
    assert saved["committed"] is True
    items = saved["items"]
    assert isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict)
    assert items[0]["excerpt"] == text
    recalled = await call("crm_memory_recall", {
        "namespace": memory_bank, "read_scope": "bank", "query": SUBJECT, "include_source": True,
    })
    facts = recalled["items"]
    assert isinstance(facts, list) and facts and isinstance(facts[0], dict)
    assert facts[0]["file_evidence"] == [items[0]["evidence"]]

    answer = f"Ten days for {call.key}."
    reflection: JsonObject = {
        "answer": answer, "confidence": 0.9, "insufficient_evidence": False,
        "citations": [{"entity_id": items[0]["fact_id"], "quote": text}],
    }
    await mock_llm_redis([{"type": "text", "content": json.dumps(reflection)}])
    result = await call("crm_memory_reflect", {"namespace": memory_bank, "read_scope": "bank", "query": SUBJECT})
    assert result["answer"] == answer and result["namespace"] == memory_bank
    citation, = require_json_array(result["citations"])
    assert isinstance(citation, dict) and citation["entity_id"] == items[0]["fact_id"]
    assert citation["quote"] == text and citation["file_evidence"] == [items[0]["evidence"]]
    assert any(text in str(request["messages"]) for request in await mock_llm_capture())


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.real_taskiq
@pytest.mark.no_test_doubles(allow_mock_llm=True)
@lifecycle_timeout
async def test_guest_crm_analysis(
    call: ToolSession, mock_llm_redis: Callable[[Sequence[object]], Awaitable[None]],
) -> None:
    title = f"Meeting {call.key}"
    contact = f"Contact {call.key}"
    await mock_llm_redis(note_analysis_responses(title, contact))
    created = await call("crm_create_note_and_analyze", {"name": title, "description": f"Met {contact}."})
    note_id = created["entity_id"]
    assert isinstance(note_id, str) and note_id
    note: JsonObject = {"note_id": note_id}
    ref: JsonObject = {"entity_id": note_id}

    async def attributes() -> JsonObject:
        saved = require_json_object((await call("crm_get_entity", ref))["entity"])
        assert saved["entity_id"] == note_id
        return require_json_object(saved["attributes"])

    try:
        first = require_json_object(created["analyze"])
        assert contact in str(first["entities"])
        assert (await call("crm_discard_analysis_draft", note)) == {**note, "status": "draft_discarded"}
        discarded = await attributes()
        assert "ai_analysis_draft" not in discarded and "ai_analysis_applied_at" not in discarded
        second = require_json_object((await call("crm_analyze_note_text", note))["analyze"])
        assert second["task_id"] != first["task_id"] and contact in str(second["entities"])
        applied = await call("crm_apply_analysis_draft", note)
        assert applied["mode"] == "apply" and applied["note_id"] == note_id
        stored = await attributes()
        assert "ai_analysis_draft" not in stored and stored["ai_analysis_applied_at"]
    finally:
        assert (await call("crm_delete_entity", ref))["entity_id"] == note_id


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_crm_retain(call: ToolSession, memory_bank: str) -> None:
    args: JsonObject = {"namespace": memory_bank, "content": f"Order {call.key} confirmed", "idempotency_key": call.key}
    first = await call("crm_memory_retain", args)
    again = await call("crm_memory_retain", args)
    assert first["created"] is True and again["created"] is False
    for key in ("note_id", "task_id"):
        assert first[key] and first[key] == again[key]


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_crm_note(call: ToolSession) -> None:
    day = utcnow().date().isoformat()
    title = f"Note {call.key}"
    fields: JsonObject = {"name": title, "description": f"Body {call.key}"}
    preview = await call("crm_create_note", {**fields, "note_date": day, "mode": "propose"})
    assert preview["mode"] == "propose" and preview["pending_action_id"]
    dates: JsonObject = {"date_from": day, "date_to": day}
    assert title not in str((await call("crm_list_notes", dates))["items"])
    created = (await call("crm_create_entity", {**fields, "entity_type": "note"}))["entity"]
    assert isinstance(created, dict) and isinstance(created["entity_id"], str)
    note_id = created["entity_id"]
    try:
        notes = (await call("crm_list_notes", {**dates, "date_to": utcnow().date().isoformat()}))["items"]
        assert isinstance(notes, list)
        assert any(isinstance(n, dict) and n["entity_id"] == note_id for n in notes)
    finally:
        assert (await call("crm_delete_entity", {"entity_id": note_id}))["entity_id"] == note_id


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_crm_activity(call: ToolSession) -> None:
    title = f"Activity {call.key}"
    created = await call("crm_create_activity_task", {"title": title, "description": call.key})
    item: JsonObject = {"work_item_id": created["work_item_id"]}
    try:
        assert title in str(await call("work_item_get", item))
        entity = (await call("crm_get_entity", {"entity_id": created["entity_id"]}))["entity"]
        assert isinstance(entity, dict) and entity["entity_id"] == created["entity_id"]
    finally:
        closed = await call("work_item_complete", {**item, "resolution_text": title})
        assert closed["newly_terminal"] is True


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_crm_graph(call: ToolSession) -> None:
    kinds = (await call("crm_list_relationship_types", {}))["items"]
    assert isinstance(kinds, list) and kinds and isinstance(kinds[0], dict)
    ids: list[str] = []
    try:
        for name in (f"Buyer {call.key}", f"Seller {call.key}"):
            created = await call("crm_create_entity", {"entity_type": "organization", "name": name})
            entity = created["entity"]
            assert isinstance(entity, dict) and isinstance(entity["entity_id"], str)
            ids.append(entity["entity_id"])
        left, right = ids
        ref: JsonObject = {"entity_id": left}
        title = f"Renamed {call.key}"
        _ = await call("crm_update_entity", {**ref, "name": title})
        saved = (await call("crm_get_entity", ref))["entity"]
        assert isinstance(saved, dict) and saved["name"] == title
        found = await call("crm_search_entities", {"query": title})
        assert left in str(found)
        linked = await call("crm_create_relationship", {
            "source_entity_id": left, "target_entity_id": right, "relationship_type": kinds[0]["type_id"],
        })
        link = linked["relationship"]
        assert isinstance(link, dict) and isinstance(link["relationship_id"], str)
        key = link["relationship_id"]
        try:
            assert key in str((await call("crm_list_relationships", ref))["items"])
            assert right in str((await call("crm_entity_related", ref))["related"])
            path = await call("crm_shortest_path", {"from_entity_id": left, "to_entity_id": right})
            assert left in str(path["path"]) and right in str(path["path"])
        finally:
            removed = await call("crm_delete_relationship", {"relationship_id": key})
            assert removed["status"] == "deleted" and removed["relationship_id"] == key
        merged = await call("crm_merge_entities", {"survivor_entity_id": left, "source_entity_id": right})
        _ = ids.pop()
        details = merged["merge"]
        assert isinstance(details, dict) and details["merged_from_entity_id"] == right
        survivor = details["entity"]
        assert isinstance(survivor, dict) and survivor["entity_id"] == left
    finally:
        for entity_id in reversed(ids):
            deleted = await call("crm_delete_entity", {"entity_id": entity_id})
            assert deleted["entity_id"] == entity_id


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@lifecycle_timeout
async def test_guest_wiki_access_and_restore(call: ToolSession, system_user2_id: str) -> None:
    title = f"Private {call.key}"
    created = await call("wiki_import_markdown", {"markdown": f"---\ntitle: {title}\n---\n\n# {title}\n"})
    page_id = created["wiki_page_id"]
    assert isinstance(page_id, str) and page_id
    ref: JsonObject = {"wiki_page_id": page_id}
    try:
        _ = await call("wiki_set_company_visible", {**ref, "company_visible": False})
        access = await call("wiki_get_access", ref)
        assert access["company_visible"] is False
        member: JsonObject = {**ref, "user_id": system_user2_id}
        _ = await call("wiki_set_member", {**member, "relation": "viewer"})
        assert system_user2_id in str((await call("wiki_get_access", ref))["members"])
        _ = await call("wiki_remove_member", member)
        assert system_user2_id not in str((await call("wiki_get_access", ref))["members"])
        _ = await call("wiki_rotate_public_link", {**ref, "enabled": False})
        _ = await call("wiki_move_page", {**ref, "parent_page_id": None, "position": 0})
        links = await call("wiki_list_backlinks", {"target_kind": "wiki_page", "target_id": page_id})
        assert links["items"] == []
        found = await call("wiki_search", {"query": title, "mode": "lexical"})
        assert page_id in str(found["items"])
        assert (await call("wiki_delete_page", ref))["deleted"] is True
        assert page_id in str((await call("wiki_list_deleted", {}))["items"])
        _ = await call("wiki_restore_page", ref)
        assert title in str((await call("wiki_get_markdown", ref))["markdown"])
    finally:
        _ = await call("wiki_delete_page", ref)


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_guest_agent_plan(call: ToolSession) -> None:
    steps: JsonValue = [{"id": "1", "title": call.key, "status": "in_progress"}]
    written = await call("agent_plan_write", {"steps": steps})
    assert call.key in str(written["plan"])
    read = await call("agent_plan_get", {}, state={"agent_plan": written["plan"]})
    assert read["plan"] == written["plan"]
    assert read["agent_plan_id"] == written["agent_plan_id"]


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_guest_mail_connection_required(call: ToolSession) -> None:
    company = require_active_company().company_id
    assert await CompanyMailConnection.for_company(company) is None
    result = await call.vm.invoke(
        call.client, call.language, call.user_id, "mail_create_mailbox",
        {"local_part": "sandbox", "provision": False, "sync_enabled": False},
        execution_id=call.key,
    )
    assert result.status == "failed" and result.error is not None
    assert f"CompanyMailConnection not found for company_id={company}" in result.error.message
    call.vm.confirm_rejection(call.language, "mail_create_mailbox", "missing_connection")


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_guest_personal_mail_requires_password(call: ToolSession) -> None:
    address = f"{call.key}@example.invalid"
    result = await call.vm.invoke(
        call.client, call.language, call.user_id, "mail_connect_personal",
        {"email_address": address, "imap_host": "imap.example.invalid", "smtp_host": "smtp.example.invalid",
         "sync_enabled": False},
        execution_id=call.key,
    )
    assert result.status == "failed" and result.error is not None, result.result
    error = result.error
    assert error.stage == "runtime" and "Tool mail_connect_personal arguments failed validation" in error.message
    assert "password" in error.message and "missing" in error.message and "Field required" in error.message
    assert address not in error.message
    call.vm.confirm_rejection(call.language, "mail_connect_personal", "missing_credentials")


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize("tool", sorted(MAIL_CALLS))
async def test_guest_mail_authorization(call: ToolSession, tool: str) -> None:
    binding_id = f"missing-{call.key}"
    result = await call.vm.invoke(
        call.client, call.language, call.user_id, tool,
        {"mailbox_binding_id": binding_id, **MAIL_CALLS[tool]},
        execution_id=call.key,
    )
    assert result.status == "failed" and result.error is not None, result.result
    assert "arguments failed validation" not in result.error.message, result.error
    assert binding_id in result.error.message, result.error
    call.vm.confirm_rejection(call.language, tool, "missing_binding")


@pytest.mark.parametrize("tool", sorted(builtin_tool_ids()))
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_guest_tool_boundary(
    language: CapabilityLanguage,
    tool: str,
    sandbox_client: SandboxClient,
    system_user_id: str,
    unique_id: str,
    vm: ToolVm,
) -> None:
    """Each negative case needs its own VM. A rejected capability terminates the invocation."""
    reply = await vm.invoke(
        sandbox_client,
        language,
        system_user_id,
        tool,
        {"unexpected_vm_argument": True},
        execution_id=unique_id,
    )
    assert reply.status == "failed" and reply.error is not None, reply.status
    if tool in GRAPH_ONLY:
        assert reply.error.stage == "security"
        assert "Tool is not published" in reply.error.message
    else:
        assert reply.error.stage == "runtime", reply.error
        assert f"Tool {tool} arguments failed validation" in reply.error.message
        assert (
            "extra_forbidden" in reply.error.message
            and "unexpected_vm_argument" in reply.error.message
        )
    vm.confirm_rejection(language, tool, "boundary")
