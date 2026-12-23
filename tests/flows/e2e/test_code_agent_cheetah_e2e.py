from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import pytest
from httpx2 import AsyncClient

from core.clients.flow_ui_client import FlowUIClient
from core.types import JsonObject
from tests.fixtures.s3 import require_s3_configured
from tests.sandbox.guest.http_helpers import (
    code_agent_headers,
    code_agent_logs,
    ensure_code_agent_catalog,
    import_code_agent_git,
    rebuild_code_agent,
    upload_code_agent_file,
)
from tests.sandbox.guest.repositories import CHEETAH, CHEETAH_WEB_URL

pytestmark = [
    pytest.mark.sandbox_vm,
    pytest.mark.e2e,
    pytest.mark.real_taskiq,
    pytest.mark.network,
    pytest.mark.timeout(600, func_only=True),
]

MockLlmQueue = Callable[[Sequence[object]], Awaitable[None]]

_EXAMPLE = Path("sdk/sandbox/examples/cheetah")

INTERFACE = {
    "start_page_id": "main",
    "pages": [
        {
            "page_id": "main",
            "title": "Code agent",
            "blocks": [
                {"type": "conversation", "block_id": "conversation"},
            ],
        }
    ],
}

CHEETAH_NODE = {
    "node_type": "code_agent",
    "language": "python",
    "invoke_kind": "cli",
    "invoke_argv": ["python3", "entry.py"],
    "git_url": CHEETAH_WEB_URL,
    "source_sha": CHEETAH.sha,
}

QUESTION = "Каково научное название гепарда?"
SPECIES = "Acinonyx jubatus"
CHEETAH_MOCK_LLM = [
    {"type": "text", "content": json.dumps(payload, ensure_ascii=False)}
    for payload in (
        {"queries": [{"query": "Cheetah", "lang": "en"}, {"query": "Гепард", "lang": "ru"}]},
        {"facts": [{
            "entity": "Cheetah",
            "property": "scientific name",
            "value": SPECIES,
            "unit": None,
            "source_text": SPECIES,
            "confidence": 1.0,
        }]},
        {"cot": "", "answer": SPECIES},
        {"reason": "Both articles give the same species name.", "status": "VALID"},
    )
]


async def _create_cheetah_flow(
    flows_client: AsyncClient,
    headers: dict[str, str],
    *,
    flow_id: str,
    node_id: str,
) -> None:
    create = await flows_client.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json={
            "flow_id": flow_id,
            "name": flow_id,
            "entry": node_id,
            "nodes": {node_id: CHEETAH_NODE},
            "edges": [{"from_node": node_id, "to_node": None}],
            "interface": INTERFACE,
        },
    )
    assert create.status_code == 200, create.text


async def _import_cheetah(
    flows_client: AsyncClient,
    headers: dict[str, str],
    *,
    flow_id: str,
    node_id: str,
) -> None:
    _ = await ensure_code_agent_catalog(flows_client, headers, flow_id=flow_id, node_id=node_id)
    status = await import_code_agent_git(
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=CHEETAH_WEB_URL,
        source_sha=CHEETAH.sha,
    )
    assert status.git_url == CHEETAH_WEB_URL
    assert status.source_sha == CHEETAH.sha
    names = {item.relative_path for item in status.files}
    assert any(f.relative_path == "agent/__init__.py" and f.file_size == 0 for f in status.files)
    for required in ("main.py", "pyproject.toml", "uv.lock", "agent/graph.py"):
        if required not in names:
            raise AssertionError(f"cheetah catalog missing {required}: {sorted(names)}")


@pytest.mark.asyncio
async def test_code_agent_cheetah_import_git_product_path(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_ch_in_{unique_id}"
    node_id = "agent"
    await _create_cheetah_flow(flows_client_http, headers, flow_id=flow_id, node_id=node_id)
    await _import_cheetah(flows_client_http, headers, flow_id=flow_id, node_id=node_id)


@pytest.mark.asyncio
async def test_code_agent_cheetah_flow_ui_chat(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    mock_llm_redis: MockLlmQueue,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    require_s3_configured()
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_ch_dk_{unique_id}"
    node_id = "agent"
    await _create_cheetah_flow(flows_client_http, headers, flow_id=flow_id, node_id=node_id)
    await _import_cheetah(flows_client_http, headers, flow_id=flow_id, node_id=node_id)
    for name in ("sandbox.toml", "entry.py", "model.py", "wiki.py"):
        await upload_code_agent_file(
            flows_client_http, headers, flow_id=flow_id, node_id=node_id, original_name=name, content=(_EXAMPLE / name).read_bytes(),
        )
    program_id = await rebuild_code_agent(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id,
        invoke_argv=["python3", "entry.py"], git_url=CHEETAH_WEB_URL, source_sha=CHEETAH.sha,
    )
    saved = await flows_client_http.get(f"/flows/api/v1/flows/{flow_id}", headers=headers)
    assert saved.status_code == 200, saved.text
    assert saved.json()["nodes"][node_id]["program_id"] == program_id
    await mock_llm_redis(list(CHEETAH_MOCK_LLM))
    base = str(flows_client_http.base_url).rstrip("/")
    sdk = FlowUIClient(f"{base}/flows", flow_id=flow_id, headers=headers, timeout=600.0)
    _ = await sdk.open(context_id=f"ctx-ch-{unique_id}")
    turn = await sdk.send(QUESTION)
    assert turn.status == "completed", turn.status
    assert turn.response.strip() == SPECIES, turn.response
    calls = await mock_llm_capture()
    assert len(calls) == 4
    assert QUESTION in json.dumps(calls[0]["messages"], ensure_ascii=False)
    messages = calls[1]["messages"]
    assert isinstance(messages, list)
    extraction = "\n".join(
        str(message["text"]) for message in messages if isinstance(message, dict) and message["role"] == "user"
    )
    for title in ("[en] Cheetah:", "[ru] Гепард:"):
        _, heading, article = extraction.partition(title)
        assert heading and SPECIES in article.split("\n\n[", 1)[0], title
    for call in calls[2:]:
        assert SPECIES in json.dumps(call["messages"], ensure_ascii=False)
    logs = await code_agent_logs(flows_client_http, headers, flow_id=flow_id, node_id=node_id)
    assert [item["event"] for item in logs if isinstance(item, dict)].count("guest.invoke.completed") == 1
