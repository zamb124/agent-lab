import base64
import json
from pathlib import Path
from typing import Any

import pytest

from apps.flows.src.models import BranchConfig, ToolReference
from apps.flows.src.models.mcp import MCPServerConfig
from apps.flows.src.models.node_config import NodeLLMConfig
from apps.flows.src.resources.merge import branch_nodes
from apps.flows.src.services.mcp_sync import sync_mcp_server_tools
from apps.flows.tools.builtin_specs import builtin_tool_ids
from apps.flows.tools.web.index_search import web_search
from core.integrations.mcp import mcp_tool_reference_id
from core.models.identity_models import User
from core.models.router_operation import RouterOperation
from core.search import PUBLIC_SEARCH_WALL_TIME_SECONDS
from core.ui_document.json_patch import apply_json_patch
from core.ui_document.protocol import (
    JSON_MEDIA_TYPE,
    JSON_PATCH_MEDIA_TYPE,
    STATE_ARTIFACT_ID,
    JsonPatchOperation,
)
from core.utils.tokens import get_token_service
from tests.files.chunked_upload_helpers import (
    chunked_upload_file,
    platform_auxiliary_upload_spec_json,
)
from tests.fixtures.auth import seed_principal
from tests.fixtures.clients import asgi_client
from tests.flows._flow_ui_session import a2a_send, a2a_send_error, text_message
from tests.flows.fixtures.state import workflow_state
from tests.flows.fixtures.tools import captured_tool_names
from tests.search.builders import ingest_runet_document
from tests.search.conftest import make_search_index_slug
from tests.search.integration.snippet_support import strip_snippet_highlight

pytestmark = pytest.mark.usefixtures("search_worker_prerequisites")

_FLOWS_BUNDLES_DIR = Path(__file__).resolve().parents[3] / "apps" / "flows" / "bundles"


async def _quick_session(web, origin: str, unique_id: str):
    return await web.post(
        "/frontend/api/public/search/session",
        headers={"origin": origin, "referer": f"{origin}/search"},
        json={"mode": "quick", "origin": origin, "expires_in_seconds": 300, "action": "run", "run_id": unique_id},
    )


async def _ingest_runet_marker(
    rag_client,
    auth_headers_system: dict[str, str],
    unique_id: str,
    marker: str,
) -> str:
    doc_text = (
        f"Public search runet integration document with marker {marker}. "
        "Длинный текст для стабильного RAG chunk и platform index search."
    )
    await ingest_runet_document(
        rag_client, auth_headers_system, text=doc_text,
        name=f"public-search-{unique_id}.md", url=f"https://public-search-runet.test/{unique_id}",
    )

    rag_search = await rag_client.post(
        "/rag/api/v1/namespaces/runet:platform/search",
        json={"query": doc_text, "limit": 3},
        headers=auth_headers_system,
    )
    assert rag_search.status_code == 200
    assert rag_search.json().get("results")

    return doc_text


def _assert_completed(payload: dict[str, Any]) -> None:
    status = payload["status"]
    assert isinstance(status, dict) and status.get("state") == "TASK_STATE_COMPLETED", payload


def _task_response_text(data: dict[str, Any]) -> str:
    message = data.get("status", {}).get("message") or {}
    parts = message.get("parts") or []
    if not parts:
        return ""
    return str(parts[0].get("text") or "")


def _captured_text(call: dict[str, Any]) -> str:
    return "\n".join(str(message.get("text") or "") for message in call["messages"])


def _parse_sse_results(text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line in text.splitlines():
        if not line.startswith("data: "):
            continue
        raw = line[6:]
        if raw == "[DONE]":
            continue
        data = json.loads(raw)
        result = data.get("result")
        if isinstance(result, dict):
            events.append(result)
    return events


def _artifact_data_part(artifact: dict[str, Any]) -> dict[str, Any]:
    parts = artifact.get("parts")
    assert isinstance(parts, list) and parts
    for part in parts:
        assert isinstance(part, dict)
        data = part.get("data")
        if isinstance(data, dict):
            return data
    raise AssertionError(f"artifact has no data part: {artifact.get('name')!r}")


def _stream_artifact_update(event: dict[str, Any]) -> dict[str, Any] | None:
    """A2A 1.0 StreamResponse: result.artifactUpdate (не kind)."""
    artifact_update = event.get("artifactUpdate")
    if isinstance(artifact_update, dict):
        return artifact_update
    return None


_STATE_EVENT_TYPES: dict[str, str] = {
    "serp_results": "search/serp/results_ready",
    "serp_results_refined": "search/serp/results_refined",
    "serp_suggestions": "search/serp/suggestions_ready",
    "serp_insights": "search/serp/insights_ready",
    "serp_completed": "search/serp/completed",
    "research_plan": "search/research/plan_ready",
    "research_search": "search/research/search_ready",
    "research_reflection": "search/research/reflection_ready",
}


def _collect_ui_events(stream_text: str) -> list[tuple[str, dict[str, Any]]]:
    """
    Собирает staged public_search updates из артефакта ``state``.

    Ноды поиска публикуют результаты в state; интерфейс объявляет их в html-блоке ``serp``,
    поэтому клиент получает snapshot (``application/json``) и патчи RFC 6902
    (``application/json-patch+json``) ровно по этим путям.
    """
    events: list[tuple[str, dict[str, Any]]] = []
    previous_by_path: dict[str, object] = {}
    state: dict[str, Any] = {}
    for event in _parse_sse_results(stream_text):
        artifact_update = _stream_artifact_update(event)
        if artifact_update is None:
            continue
        artifact = artifact_update.get("artifact")
        if not isinstance(artifact, dict) or artifact.get("artifactId") != STATE_ARTIFACT_ID:
            continue
        raw_parts = artifact.get("parts")
        assert isinstance(raw_parts, list) and raw_parts, artifact
        for part in raw_parts:
            assert isinstance(part, dict), part
            media_type = part.get("mediaType")
            if media_type == JSON_MEDIA_TYPE:
                snapshot = part.get("data")
                assert isinstance(snapshot, dict), part
                state = dict(snapshot)
            elif media_type == JSON_PATCH_MEDIA_TYPE:
                operations = part.get("data")
                assert isinstance(operations, list), part
                state = dict(
                    apply_json_patch(
                        state,
                        [JsonPatchOperation.model_validate(operation) for operation in operations],
                    )
                )
            else:
                raise AssertionError(f"unexpected state part mediaType: {media_type!r}")
        for path, event_type in _STATE_EVENT_TYPES.items():
            payload = state.get(path)
            if not isinstance(payload, dict) or previous_by_path.get(path) == payload:
                continue
            previous_by_path[path] = payload
            events.append((event_type, payload))
    return events


async def _post_research_stream(
    client,
    *,
    unique_id: str,
    content: str,
    variables: dict[str, object] | None = None,
) -> str:
    metadata: dict[str, object] = {"branch": "research"}
    if variables is not None:
        metadata["variables"] = variables
    stream_response = await client.post(
        "/flows/api/v1/public_search",
        json={
            "jsonrpc": "2.0",
            "id": f"public-search-research-stream-{unique_id}",
            "method": "SendStreamingMessage",
            "params": {
                "message": {
                    "messageId": f"public-search-research-stream-message-{unique_id}",
                    "role": "ROLE_USER",
                    "parts": [{"text": content}],
                },
                "metadata": metadata,
            },
        },
    )
    assert stream_response.status_code == 200, stream_response.text
    assert "text/event-stream" in stream_response.headers.get("content-type", "")
    return stream_response.text


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(180, func_only=True)
@pytest.mark.usefixtures("search_system_context")
@pytest.mark.parametrize("entry", ["internal", "anonymous", "customer"])
async def test_public_search_flow_calls_search_mcp_without_monkeypatches(
    entry,
    frontend_di,
    frontend_app,
    flows_client,
    search_service,
    rag_service,
    rag_client,
    rag_worker,
    inference_service,
    enable_serp_rerank,
    auth_headers_system,
    client,
    di,
    mock_llm_redis,
    mock_llm_capture,
    unique_id,
) -> None:
    # rag_service (HTTP :9002) обязателен: search MCP index_search ходит в RAG по HTTP,
    # а rag_client — только in-process ASGI и сервер не поднимает.
    _ = search_service, rag_service, rag_worker, inference_service, enable_serp_rerank
    marker = f"public_search_runet_marker_{unique_id}"
    doc_text = await _ingest_runet_marker(
        rag_client,
        auth_headers_system,
        unique_id,
        marker,
    )
    query = doc_text
    await mock_llm_redis(
        [
            {
                "type": "text",
                "content": "SEARCH_FLOW_OK",
            }
        ]
    )
    search_mcp_server = await MCPServerConfig.get(MCPServerConfig.server_row_id_for_active_company("search"))
    assert search_mcp_server is not None
    synced_tool_ids, _ = await sync_mcp_server_tools(
        variables_service=di.variables_service,
        flow_access_service=di.flow_access_service,
        server_config=search_mcp_server,
    )
    assert set(synced_tool_ids) >= {
        mcp_tool_reference_id("search", "meta_web_search"),
        mcp_tool_reference_id("search", "refine_serp"),
        mcp_tool_reference_id("search", "search_suggest"),
        mcp_tool_reference_id("search", "search_result_insights"),
    }

    message = text_message(context_id=f"search-mcp-{unique_id}", text=query)
    if entry != "internal":
        owner = await seed_principal(frontend_di, unique_id=unique_id, roles=["owner"]) if entry == "customer" else None
        origin = "http://testserver"
        async with asgi_client(frontend_app, peer_id=unique_id, origin=origin, follow_redirects=True) as web:
            if owner:
                web.cookies.set("auth_token", owner.token)
            issued = await _quick_session(web, origin, unique_id)
        assert issued.status_code == 200
        session = issued.json()
        token = get_token_service().validate_token(session["token"])
        assert token is not None
        assert (session["remaining_units"], session["research_units"]) == ((None, None) if owner else (19, 5))
        headers = {"Authorization": f"Bearer {session['token']}", "Origin": origin}
        path = f"embed/{session['embed_id']}"
        payload = await a2a_send(flows_client, flow_id=path, message=message, auth_headers=headers)
        _assert_completed(payload)
        activity = RouterOperation.objects.filter(company_id="system", user_id=token.user_id, endpoint="rerank")
        operations = await activity.all()
        assert operations and all(
            item.state == "settled" and item.project_id == "inference" and item.held_rub == 0
            and item.receipt is not None and item.pending_receipt is None
            for item in operations
        )
        calls_before_retry = len(await mock_llm_capture())
        retry = await a2a_send_error(
            flows_client, flow_id=path, message=message, auth_headers={**headers, "Accept-Language": "ru"},
        )
        assert retry["code"] == -32000
        assert len(await mock_llm_capture()) == calls_before_retry
        assert {item.operation_id for item in await activity.all()} == {item.operation_id for item in operations}
        if owner:
            user = await User.get(owner.user_id)
            assert user and user.active_company_id == owner.company_id and "system" not in user.companies
        else:
            assert "уже запущен" in retry["message"]
            english = await a2a_send_error(
                flows_client, flow_id=path, message=message, auth_headers={**headers, "Accept-Language": "en"},
            )
            assert english["code"] == retry["code"] and "already started" in english["message"]
            assert len(await mock_llm_capture()) == calls_before_retry
    else:
        payload = await a2a_send(client, flow_id="public_search", message=message)
    _assert_completed(payload)
    search_artifact = json.loads(_task_response_text(payload))
    assert search_artifact["kind"] == "public_search_serp"
    assert search_artifact["version"] == 1
    assert search_artifact["flow_id"] == "public_search"
    assert search_artifact["mode"] == "quick"
    assert search_artifact["query"] == query
    assert search_artifact["answer"] == "SEARCH_FLOW_OK"
    assert search_artifact["results"]
    markdown_sources = search_artifact["markdown_sources"]
    first_result = search_artifact["results"][0]
    first_url = first_result["url"].replace(" ", "%20").replace("(", "%28").replace(")", "%29")
    assert markdown_sources.startswith("1. [")
    assert f"]({first_url})" in markdown_sources
    assert search_artifact["providers"]["index"]["ok"] is True
    snippet = strip_snippet_highlight(search_artifact["results"][0].get("snippet", ""))
    assert marker in snippet
    assert search_artifact["suggestions"]
    assert search_artifact["followups"]
    assert search_artifact["result_insights"]

    for tool_name in ["meta_web_search", "search_suggest", "search_result_insights"]:
        tool_ref = await ToolReference.get(
            ToolReference.row_id_for_active_company(mcp_tool_reference_id("search", tool_name))
        )
        assert tool_ref is not None
        assert tool_ref.mcp_server_id == "search"
        assert tool_ref.mcp_tool_name == tool_name

    calls = await mock_llm_capture()
    prompt_text = "\n".join(_captured_text(call) for call in calls)
    assert query in prompt_text
    assert '"index"' in prompt_text
    assert '"ok": true' in prompt_text
    assert '"selected": true' in prompt_text
    assert '"tavily"' not in prompt_text
    assert '"source": 1' in prompt_text
    assert '"snippet"' in prompt_text
    assert marker in prompt_text
    assert "Markdown-источники для финального ответа" in prompt_text
    assert "Не повторяй их" in prompt_text
    assert markdown_sources in prompt_text
    assert '"actions"' not in prompt_text
    assert '"favicon_url"' not in prompt_text
    assert search_artifact["result_insights"][0]["actions"]


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(180, func_only=True)
async def test_public_search_resolves_followup_for_retrieval(
    search_service,
    rag_service,
    rag_client,
    rag_worker,
    inference_service,
    enable_serp_rerank,
    auth_headers_system,
    client,
    mock_llm_redis,
    mock_llm_capture,
    unique_id,
) -> None:
    _ = search_service, rag_service, rag_worker, inference_service, enable_serp_rerank
    marker = f"public_search_followup_{unique_id}"
    query = await _ingest_runet_marker(rag_client, auth_headers_system, unique_id, marker)
    clarification = "Где опубликован этот документ?"
    await mock_llm_redis([
        {"type": "text", "content": query},
        {"type": "text", "content": "FOLLOWUP_OK [1]"},
    ])
    followup = await a2a_send(
        client,
        flow_id="public_search",
        message=text_message(context_id=f"followup-{unique_id}", text=clarification),
        metadata={"variables": {"search_history": [{"question": query, "answer": "SEARCH_FLOW_STREAM_OK"}]}},
    )
    _assert_completed(followup)
    artifact = json.loads(_task_response_text(followup))
    assert artifact["query"] == clarification
    assert artifact["effective_query"] == query
    assert artifact["answer"] == "FOLLOWUP_OK [1]"
    assert artifact["suggestions"][0]["text"].startswith(query)
    assert marker in strip_snippet_highlight(artifact["results"][0]["snippet"])
    calls = await mock_llm_capture()
    assert any(clarification in _captured_text(call) and "SEARCH_FLOW_STREAM_OK" in _captured_text(call) for call in calls)


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(180, func_only=True)
async def test_public_search_quick_streams_staged_preview_then_refined(
    search_service,
    rag_service,
    rag_client,
    rag_worker,
    inference_service,
    enable_serp_rerank,
    auth_headers_system,
    client,
    mock_llm_redis,
    unique_id,
) -> None:
    # rag_service (HTTP :9002) обязателен: search MCP index_search ходит в RAG по HTTP.
    # inference_service нужен для reranker в refine-стадии.
    _ = search_service, rag_service, rag_worker, inference_service, enable_serp_rerank
    marker = f"public_search_staged_marker_{unique_id}"
    query = await _ingest_runet_marker(
        rag_client,
        auth_headers_system,
        unique_id,
        marker,
    )
    await mock_llm_redis([{"type": "text", "content": "STAGED_OK"}])

    stream_response = await client.post(
        "/flows/api/v1/public_search",
        json={
            "jsonrpc": "2.0",
            "id": f"public-search-staged-{unique_id}",
            "method": "SendStreamingMessage",
            "params": {
                "message": {
                    "messageId": f"public-search-staged-message-{unique_id}",
                    "role": "ROLE_USER",
                    "parts": [{"text": query}],
                },
                "metadata": {"branch": "quick"},
            },
        },
    )
    assert stream_response.status_code == 200, stream_response.text
    assert "text/event-stream" in stream_response.headers.get("content-type", "")
    ui_events = _collect_ui_events(stream_response.text)
    ui_payloads = {event_type: payload for event_type, payload in ui_events}

    assert ui_payloads["search/serp/suggestions_ready"]["phase"] == "suggestions"
    assert ui_payloads["search/serp/suggestions_ready"]["followups"]
    assert ui_payloads["search/serp/insights_ready"]["phase"] == "insights"
    assert ui_payloads["search/serp/insights_ready"]["result_insights"]
    assert ui_payloads["search/serp/completed"]["kind"] == "public_search_serp"
    assert ui_payloads["search/serp/completed"]["answer"] == "STAGED_OK"
    assert ui_payloads["search/serp/completed"]["markdown_sources"].startswith("1. [")

    event_types = [event_type for event_type, _payload in ui_events]

    # Preview-стадия: ранний SERP без реранка, помеченный rank_stage=preview и с serp_cache_key
    # (для quick пул кэшируется всегда, чтобы refine мог его доранжировать).
    assert "search/serp/results_ready" in event_types
    preview = next(payload for et, payload in ui_events if et == "search/serp/results_ready")
    assert event_types[:2] == ["search/serp/results_ready", "search/serp/results_refined"]
    assert preview["rank_stage"] == "preview"
    assert preview["query"] == query
    assert preview["providers"]
    assert preview["total_count"] >= len(preview["results"])
    assert preview["offset"] == 0
    assert preview["results"]
    assert isinstance(preview["serp_cache_key"], str) and preview["serp_cache_key"] != ""

    # Refined-стадия: доранжированный порядок доезжает отдельным событием, не перезапуская ответ.
    assert "search/serp/results_refined" in event_types
    refined = next(payload for et, payload in ui_events if et == "search/serp/results_refined")
    assert refined["rank_stage"] == "refined"
    assert refined["serp_cache_key"] != preview["serp_cache_key"]
    assert refined["results"]
    completed = next(payload for et, payload in ui_events if et == "search/serp/completed")
    assert completed["results"] == refined["results"]
    assert event_types.index("search/serp/results_refined") < event_types.index("search/serp/suggestions_ready")
    for index, item in enumerate(refined["results"], 1):
        url = item["url"].replace(" ", "%20").replace("(", "%28").replace(")", "%29")
        assert f"]({url})" in completed["markdown_sources"].splitlines()[index - 1]


def test_quick_disables_reasoning_for_every_llm_step() -> None:
    bundle = json.loads((_FLOWS_BUNDLES_DIR / "public_search" / "flow.json").read_text())
    base = bundle["nodes"]
    quick = branch_nodes(base, BranchConfig.model_validate(bundle["branches"]["quick"]))
    deep = branch_nodes(base, BranchConfig.model_validate(bundle["branches"]["deep"]))
    for branch in (quick, deep):
        assert {node["node_type"] for node in branch.values()} == {"mcp", "llm_node"}
        assert {node["tool_name"] for node in branch.values() if node["node_type"] == "mcp"} == {
            "prepare_search_inputs", "build_search_query", "meta_web_search", "refine_serp",
            "prepare_search_prompt", "build_search_artifact",
        }
    assert "search_answer" in quick
    for name, node in quick.items():
        if node["node_type"] == "llm_node":
            config = NodeLLMConfig.model_validate(node["llm"])
            assert config.reasoning_effort == "none", name
            assert node["llm"] == {**base[name]["llm"], "reasoning_effort": "none"}
            assert deep[name]["llm"] == base[name]["llm"]


def test_public_search_bundle_contract() -> None:
    """Каждый узел кода явно закрепляет run независимо от порядка вспомогательных функций."""
    bundle = json.loads((_FLOWS_BUNDLES_DIR / "public_search" / "flow.json").read_text())
    assert bundle["timeout"] == PUBLIC_SEARCH_WALL_TIME_SECONDS

    def _assert_nodes(nodes: dict[str, Any], scope: str) -> None:
        for node_id, node in nodes.items():
            if node.get("node_type") == "code":
                assert node.get("entrypoint") == "run", f"{scope}:{node_id}"
            timeout = node.get("node_timeout_seconds")
            if timeout is None:
                continue
            assert timeout >= PUBLIC_SEARCH_WALL_TIME_SECONDS, (
                f"{scope}:{node_id} timeout={timeout}"
            )

    _assert_nodes(bundle["nodes"], "base")
    for branch_id, branch in bundle.get("branches", {}).items():
        branch_nodes = branch.get("nodes")
        if isinstance(branch_nodes, dict):
            _assert_nodes(branch_nodes, branch_id)


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(180, func_only=True)
@pytest.mark.parametrize("entry", ["internal", "guest-upload", "customer-upload"])
async def test_public_search_with_file_reads_file_before_search(
    entry,
    frontend_di,
    frontend_app,
    flows_client,
    search_service,
    inference_service,
    enable_serp_rerank,
    client,
    mock_llm_redis,
    mock_llm_capture,
    unique_id,
) -> None:
    _ = search_service, inference_service, enable_serp_rerank
    query = f"Найди официальные условия договора {unique_id}"
    file_name = f"contract-search-{unique_id}.txt"
    file_text = (
        "Договор бронирования. Ракурс Вальдштейн. "
        "Ключевые условия: депозит, отмена бронирования, ответственность сторон."
    )
    summary = (
        "- Файл про договор бронирования Ракурс Вальдштейн.\n"
        "- Важны депозит, отмена бронирования и ответственность сторон.\n"
        "Ключевые термины: договор бронирования, депозит, отмена, ответственность."
    )
    await mock_llm_redis(
        [
            {
                "type": "tool_call",
                "tool": "read_file",
                "args": {"names": [file_name]},
            },
            {
                "type": "text",
                "content": summary,
            },
            {
                "type": "text",
                "content": "SEARCH_WITH_FILE_OK",
            },
        ]
    )

    headers = {"A2A-Version": "1.0"}
    path = "/flows/api/v1/public_search"
    guest = entry != "internal"
    if guest:
        origin = "http://testserver"
        async with asgi_client(frontend_app, peer_id=unique_id, origin=origin, follow_redirects=True) as web:
            if entry == "customer-upload":
                owner = await seed_principal(frontend_di, unique_id=unique_id, roles=["owner"])
                web.cookies.set("auth_token", owner.token)
            issued = await _quick_session(web, origin, unique_id)
            assert issued.status_code == 200
            session = issued.json()
            headers.update({"Authorization": f"Bearer {session['token']}", "Origin": origin})
            attachment = await chunked_upload_file(
                web, headers, content=file_text.encode(), original_name=file_name, content_type="text/plain",
                spec_json=platform_auxiliary_upload_spec_json(is_public=False), files_api_prefix="/frontend/api/v1/files",
            )
            assert attachment.status_code == 200
        part = {"url": attachment.json()["url"]}
        path = f"/flows/api/v1/embed/{session['embed_id']}"
    else:
        part = {"raw": base64.b64encode(file_text.encode("utf-8")).decode("utf-8")}
    def message_payload(method: str, file_part: dict[str, str]) -> dict[str, object]:
        return {
            "jsonrpc": "2.0", "id": f"public-search-file-{unique_id}", "method": method,
            "params": {
                "message": {
                    "messageId": f"public-search-file-message-{unique_id}",
                    "contextId": f"ctx-{unique_id}", "role": "ROLE_USER",
                    "parts": [{"text": query}, {**file_part, "filename": file_name, "mediaType": "text/plain"}],
                },
                "metadata": {"branch": "quick"},
            },
        }

    if guest:
        # Neither an inline upload nor an external URL spends the valid session.
        for invalid in ({"raw": "YWJj"}, {"url": "https://example.invalid/contract.txt"}):
            rejected = await flows_client.post(path, headers=headers, json=message_payload("SendMessage", invalid))
            assert rejected.status_code == 200
            assert rejected.json()["error"] == {"code": -32602, "message": "Public attachments require a session upload"}
    stream_response = await (flows_client if guest else client).post(
        path, headers=headers, json=message_payload("SendStreamingMessage", part),
    )

    assert stream_response.status_code == 200, stream_response.text
    ui_events = _collect_ui_events(stream_response.text)
    completed_payload = next(
        (payload for et, payload in ui_events if et == "search/serp/completed"),
        None,
    )

    assert completed_payload is not None, stream_response.text
    assert completed_payload["query"] == query
    assert "[FILE]" not in completed_payload["query"]
    assert completed_payload["answer"] == "SEARCH_WITH_FILE_OK"
    assert completed_payload["file_context"] == summary
    assert "Краткий контекст приложенных файлов" in completed_payload["effective_query"]
    assert "Ключевые термины" in completed_payload["effective_query"]

    calls = await mock_llm_capture()
    assert any("read_file" in captured_tool_names(call) for call in calls)
    prompt_text = "\n".join(_captured_text(call) for call in calls)
    assert file_name in prompt_text
    assert "Ключевые условия" in prompt_text
    assert "[FILE]" not in completed_payload["effective_query"]


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(180, func_only=True)
@pytest.mark.usefixtures("search_system_context")
@pytest.mark.sandbox_vm
async def test_public_search_source_branch_calls_browser_tool_without_builtin_bypass(
    client,
    mock_llm_redis,
    mock_llm_capture,
    unique_id,
) -> None:
    tool_ref = await ToolReference.get(ToolReference.row_id_for_active_company("browser_page_markdown"))
    assert tool_ref is not None
    assert "tools.call_builtin" not in (tool_ref.code or "")

    await mock_llm_redis(
        [
            {
                "type": "tool_call",
                "tool": "browser_page_markdown",
                "args": {
                    "url": "https://example.com/source-ai",
                    "server_id": "missing_browser_for_test",
                },
            },
            {
                "type": "text",
                "content": "SOURCE_AI_OK",
            },
        ]
    )

    payload = await a2a_send(
        client,
        flow_id='public_search',
        message=text_message(context_id=f'source-ai-{unique_id}', text='AI по источнику https://example.com/source-ai'),
        branch_id='source',
    )
    _assert_completed(payload)
    response_text = _task_response_text(payload)
    assert "SOURCE_AI_OK" in response_text
    assert "Capability is not declared in manifest" not in response_text
    assert "tools.call_builtin" not in response_text

    calls = await mock_llm_capture()
    assert any("browser_page_markdown" in captured_tool_names(call) for call in calls)
    prompt_text = "\n".join(_captured_text(call) for call in calls)
    assert "missing_browser_for_test" in prompt_text
    assert "tools.call_builtin" not in prompt_text


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(180, func_only=True)
async def test_public_search_runet_empty_index_honest(
    search_service,
    rag_service,
    search_client,
    rag_client,
    rag_worker,
    inference_service,
    auth_headers_system,
    client,
    mock_llm_redis,
    mock_llm_capture,
    unique_id,
) -> None:
    # rag_service (HTTP :9002) обязателен: search MCP index_search ходит в RAG по HTTP.
    _ = search_service, rag_service, rag_worker, inference_service
    search_index_id = make_search_index_slug(f"empty_{unique_id}")
    rag_namespace_id = f"{search_index_id}:ns"

    create_index = await search_client.post(
        "/search/api/v1/search-indexes",
        json={
            "search_index_id": search_index_id,
            "display_name": f"Public search empty {unique_id}",
            "rag_namespace_id": rag_namespace_id,
            "rag_collection_id": search_index_id,
        },
    )
    assert create_index.status_code == 201

    namespace_response = await rag_client.post(
        "/rag/api/v1/namespaces",
        json={"name": rag_namespace_id, "description": "public search empty index"},
        headers=auth_headers_system,
    )
    assert namespace_response.status_code in {201, 400}

    query = f"public_search_empty_runet_query_{unique_id}"
    await mock_llm_redis(
        [
            {
                "type": "text",
                "content": "EMPTY_RUNET_OK",
            }
        ]
    )

    payload = await a2a_send(
        client,
        flow_id='public_search',
        message=text_message(context_id=f'empty-runet-{unique_id}', text=query),
        metadata={'variables': {'search_providers': [f'index:{search_index_id}']}},
    )
    _assert_completed(payload)
    search_artifact = json.loads(_task_response_text(payload))
    assert search_artifact["results"] == []
    assert search_artifact["providers"]["index"]["ok"] is False
    assert search_artifact["providers"]["index"]["error"] == "index returned no results"
    assert "tavily" not in search_artifact["providers"]

    calls = await mock_llm_capture()
    prompt_text = "\n".join(_captured_text(call) for call in calls)
    assert query in prompt_text
    assert "index returned no results" in prompt_text
    assert search_artifact["answer"] == "EMPTY_RUNET_OK"


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(240, func_only=True)
@pytest.mark.sandbox_vm
async def test_public_search_research_branch_runs_agentic_loop(
    search_service,
    rag_service,
    rag_client,
    rag_worker,
    inference_service,
    auth_headers_system,
    client,
    mock_llm_redis,
    mock_llm_capture,
    unique_id,
) -> None:
    # rag_service (HTTP :9002) обязателен: web_search index provider ходит в RAG по HTTP.
    # Браузер (browser_page_markdown) в тестовой среде недоступен, поэтому read-wave
    # переносит сбои чтения без падения графа — проверяем именно durable-цикл и контракт отчёта.
    _ = search_service, rag_service, rag_worker, inference_service
    assert "web_search" in builtin_tool_ids()

    marker = f"public_search_research_marker_{unique_id}"
    query = await _ingest_runet_marker(
        rag_client,
        auth_headers_system,
        unique_id,
        marker,
    )

    plan_json = json.dumps(
        {
            "brief": f"Исследование по маркеру {marker}",
            "sub_questions": ["Что это за документ?", "Какие ключевые условия?"],
            "queries": [query],
            "outline": ["Обзор", "Детали"],
        },
        ensure_ascii=False,
    )
    reflect_json = json.dumps(
        {"need_more": False, "gap_queries": [], "coverage_note": "Данных достаточно"},
        ensure_ascii=False,
    )
    report_text = (
        "RESEARCH_REPORT_OK\n\n## Обзор\nКлючевой факт исследования.\n\n"
        "## Что дальше\n- Проверить дополнительные источники."
    )
    await mock_llm_redis(
        [
            {"type": "text", "content": plan_json},
            {"type": "text", "content": reflect_json},
            {"type": "text", "content": report_text},
        ]
    )

    payload = await a2a_send(
        client,
        flow_id='public_search',
        message=text_message(context_id=f'research-{unique_id}', text=query),
        metadata={'variables': {'search_providers': ['runet']}},
        branch_id='research',
    )
    _assert_completed(payload)
    artifact = json.loads(_task_response_text(payload))
    assert artifact["kind"] == "public_search_research_report"
    assert artifact["version"] == 1
    assert artifact["flow_id"] == "public_search"
    assert artifact["mode"] == "research"
    assert artifact["query"] == query
    assert artifact["brief"] == f"Исследование по маркеру {marker}"
    assert artifact["sub_questions"] == ["Что это за документ?", "Какие ключевые условия?"]
    assert artifact["outline"] == ["Обзор", "Детали"]
    assert "RESEARCH_REPORT_OK" in artifact["report"]
    assert isinstance(artifact["sources"], list)
    assert artifact["iterations"] >= 1
    assert artifact["coverage_note"] == "Данных достаточно"
    assert isinstance(artifact["markdown_sources"], str)

    calls = await mock_llm_capture()
    prompt_text = "\n".join(_captured_text(call) for call in calls)
    assert "Linnex Deep Research" in prompt_text
    assert query in prompt_text


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(180, func_only=True)
async def test_web_search_builtin_returns_runet_results(
    sandbox_client,
    search_service,
    rag_service,
    rag_client,
    rag_worker,
    inference_service,
    auth_headers_system,
    search_system_context,
    unique_id,
) -> None:
    _ = search_service, rag_service, rag_worker, inference_service, search_system_context
    marker = f"public_search_web_search_marker_{unique_id}"
    query = await _ingest_runet_marker(
        rag_client,
        auth_headers_system,
        unique_id,
        marker,
    )
    state = workflow_state(
        flow_id="public_search",
        unique_id=unique_id,
        user_id=search_system_context.user.user_id,
        content=query,
    )
    raw = await web_search.with_dependencies((sandbox_client,)).run(
        {
            "query": query,
            "providers": ["runet"],
            "provider_strategy": "merge",
            "language": "ru",
            "region": "ru",
            "mode": "research",
            "limit": 5,
        },
        state,
    )
    assert isinstance(raw, dict)
    results = raw["results"]
    assert isinstance(results, list)
    assert len(results) >= 1
    first = results[0]
    assert isinstance(first, dict)
    assert marker in strip_snippet_highlight(str(first.get("snippet", "")))


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(240, func_only=True)
@pytest.mark.sandbox_vm
async def test_public_search_research_branch_streams_ui_events(
    search_service,
    rag_service,
    rag_client,
    rag_worker,
    inference_service,
    auth_headers_system,
    client,
    mock_llm_redis,
    unique_id,
) -> None:
    _ = search_service, rag_service, rag_worker, inference_service
    marker = f"public_search_research_stream_marker_{unique_id}"
    query = await _ingest_runet_marker(
        rag_client,
        auth_headers_system,
        unique_id,
        marker,
    )
    plan_json = json.dumps(
        {
            "brief": f"Исследование по маркеру {marker}",
            "sub_questions": ["Что это за документ?"],
            "queries": [query],
            "outline": ["Обзор"],
        },
        ensure_ascii=False,
    )
    reflect_json = json.dumps(
        {"need_more": False, "gap_queries": [], "coverage_note": "Данных достаточно"},
        ensure_ascii=False,
    )
    report_text = "RESEARCH_STREAM_OK\n\n## Обзор\nКлючевой факт."
    await mock_llm_redis(
        [
            {"type": "text", "content": plan_json},
            {"type": "text", "content": reflect_json},
            {"type": "text", "content": report_text},
        ]
    )

    stream_text = await _post_research_stream(
        client,
        unique_id=unique_id,
        content=query,
        variables={"search_providers": ["runet"]},
    )
    ui_events = _collect_ui_events(stream_text)
    event_types = [event_type for event_type, _payload in ui_events]

    assert "search/research/plan_ready" in event_types
    assert event_types.count("search/research/search_ready") == 1
    assert "search/research/reflection_ready" in event_types
    assert "search/serp/completed" in event_types

    plan_payload = next(payload for et, payload in ui_events if et == "search/research/plan_ready")
    assert plan_payload["kind"] == "public_search_research_update"
    assert plan_payload["phase"] == "plan"
    assert plan_payload["mode"] == "research"
    assert plan_payload["brief"] == f"Исследование по маркеру {marker}"
    assert plan_payload["queries"] == [query]

    search_payloads = [payload for et, payload in ui_events if et == "search/research/search_ready"]
    first_search = search_payloads[0]
    assert first_search["phase"] == "search"
    assert first_search["iteration"] == 0
    assert first_search["queries"][0]["error"] == ""
    assert first_search["queries"][0]["count"] >= 1, first_search["queries"]
    assert first_search["found"] >= 1, first_search

    reflect_payload = next(
        payload for et, payload in ui_events if et == "search/research/reflection_ready"
    )
    assert reflect_payload["phase"] == "reflect"
    assert reflect_payload["need_more"] is False
    assert reflect_payload["coverage_note"] == "Данных достаточно"

    completed_payload = next(payload for et, payload in ui_events if et == "search/serp/completed")
    assert completed_payload["kind"] == "public_search_research_report"
    assert completed_payload["mode"] == "research"
    assert "RESEARCH_STREAM_OK" in completed_payload["report"]


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(240, func_only=True)
@pytest.mark.sandbox_vm
async def test_public_search_research_branch_runs_second_search_wave(
    search_service,
    rag_service,
    rag_client,
    rag_worker,
    inference_service,
    auth_headers_system,
    client,
    mock_llm_redis,
    mock_llm_capture,
    unique_id,
) -> None:
    _ = search_service, rag_service, rag_worker, inference_service
    marker_a = f"public_search_research_wave_a_{unique_id}"
    marker_b = f"public_search_research_wave_b_{unique_id}"
    query_a = await _ingest_runet_marker(
        rag_client,
        auth_headers_system,
        f"{unique_id}-a",
        marker_a,
    )
    gap_query = await _ingest_runet_marker(
        rag_client,
        auth_headers_system,
        f"{unique_id}-b",
        marker_b,
    )

    plan_json = json.dumps(
        {
            "brief": f"Исследование по маркерам {marker_a}",
            "sub_questions": ["Что это за документ A?"],
            "queries": [query_a],
            "outline": ["Обзор", "Детали"],
        },
        ensure_ascii=False,
    )
    reflect_json = json.dumps(
        {
            "need_more": True,
            "gap_queries": [gap_query],
            "coverage_note": "Нужны дополнительные данные по маркеру B",
        },
        ensure_ascii=False,
    )
    report_text = (
        "RESEARCH_SECOND_WAVE_OK\n\n## Обзор\nОтчёт после второй волны поиска.\n\n"
        "## Что дальше\n- Проверить дополнительные источники."
    )
    await mock_llm_redis(
        [
            {"type": "text", "content": plan_json},
            {"type": "text", "content": reflect_json},
            {"type": "text", "content": report_text},
        ]
    )

    stream_text = await _post_research_stream(
        client,
        unique_id=unique_id,
        content=query_a,
        # Оба документа уже в общем индексе. Один результат на запрос
        # оставляет B для второй волны после дедупликации URL из первой.
        variables={"search_providers": ["runet"], "research_search_limit_per_query": 1},
    )
    ui_events = _collect_ui_events(stream_text)
    search_payloads = [payload for et, payload in ui_events if et == "search/research/search_ready"]
    assert len(search_payloads) == 2
    assert search_payloads[0]["iteration"] == 0
    assert search_payloads[0]["queries"][0]["error"] == ""
    assert search_payloads[0]["queries"][0]["count"] >= 1, search_payloads[0]["queries"]
    assert search_payloads[0]["found"] >= 1, search_payloads[0]
    assert search_payloads[1]["iteration"] == 1
    assert search_payloads[1]["queries"][0]["query"] == gap_query
    assert search_payloads[1]["queries"][0]["error"] == ""
    assert search_payloads[1]["queries"][0]["count"] >= 1, search_payloads[1]["queries"]
    assert search_payloads[1]["found"] >= 1, search_payloads[1]
    for wave, suffix in zip(search_payloads, ("a", "b"), strict=True):
        assert wave["candidates"][0]["url"] == f"https://public-search-runet.test/{unique_id}-{suffix}"

    reflect_payload = next(
        payload for et, payload in ui_events if et == "search/research/reflection_ready"
    )
    assert reflect_payload["need_more"] is True
    assert reflect_payload["gap_queries"] == [gap_query]
    assert reflect_payload["coverage_note"] == "Нужны дополнительные данные по маркеру B"

    completed_payload = next(payload for et, payload in ui_events if et == "search/serp/completed")
    assert completed_payload["kind"] == "public_search_research_report"
    assert completed_payload["mode"] == "research"
    assert completed_payload["coverage_note"] == "Нужны дополнительные данные по маркеру B"
    assert completed_payload["iterations"] == 1
    assert "RESEARCH_SECOND_WAVE_OK" in completed_payload["report"]

    calls = await mock_llm_capture()
    prompt_text = "\n".join(_captured_text(call) for call in calls)
    assert marker_a in prompt_text
    assert "Linnex Deep Research" in prompt_text
