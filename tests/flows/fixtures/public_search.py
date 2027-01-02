"""Contracts shared by the search worker integration and the isolated Router."""

from httpx2 import AsyncClient, Response

from apps.flows.di import FlowsDi
from apps.flows.src.models.mcp import MCPServerConfig
from apps.flows.src.services.mcp_sync import sync_mcp_server_tools
from core.clients.flow_ui_client import task_state
from core.integrations.mcp import mcp_tool_reference_id
from core.types import JsonObject, parse_json_object, require_json_object
from tests.flows._a2a_v1 import SUBSCRIBE_TO_TASK, a2a_headers, a2a_rpc, parse_sse
from tests.search.builders import ingest_runet_document


async def quick_session(web: AsyncClient, origin: str, unique_id: str) -> Response:
    return await web.post(
        "/frontend/api/public/search/session",
        headers={"origin": origin, "referer": f"{origin}/search"},
        json={"mode": "quick", "origin": origin, "expires_in_seconds": 300, "action": "run", "run_id": unique_id},
    )


async def ingest_runet_marker(
    rag_client: AsyncClient,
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
    assert parse_json_object(rag_search.content).get("results")

    return doc_text


def assert_completed(payload: JsonObject) -> None:
    status = payload["status"]
    assert isinstance(status, dict) and status.get("state") == "TASK_STATE_COMPLETED", payload


def task_response_text(data: JsonObject) -> str:
    status = require_json_object(data["status"])
    message = require_json_object(status["message"])
    parts = message["parts"]
    assert isinstance(parts, list) and parts
    text = require_json_object(parts[0])["text"]
    assert isinstance(text, str)
    return text


async def sync_search_tools(di: FlowsDi) -> None:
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

def sse_results(text: str) -> list[JsonObject]:
    return [require_json_object(frame["result"]) for frame in map(require_json_object, parse_sse(text))]


async def assert_search_resume(
    flows_client: AsyncClient, path: str, headers: dict[str, str], payload: JsonObject,
) -> None:
    resumed = await flows_client.post(
        f"/flows/api/v1/{path}", headers=a2a_headers(headers),
        json=a2a_rpc(SUBSCRIBE_TO_TASK, {"id": payload["id"]}),
    )
    assert resumed.status_code == 200 and "text/event-stream" in resumed.headers["content-type"]
    [snapshot] = sse_results(resumed.text)
    restored = require_json_object(snapshot["task"])
    assert restored["id"] == payload["id"] and restored["contextId"] == payload["contextId"]
    assert_completed(restored)
    assert task_state(restored)["serp_completed"] == task_state(payload)["serp_completed"]
