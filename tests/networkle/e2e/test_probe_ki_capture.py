"""Probe: какие LLM-вызовы делает knowledge import graph mode (memory-эра)."""
from __future__ import annotations

import json

import pytest
from httpx2 import AsyncClient

from tests.networkle.e2e._json_helpers import analysis_output, http_json, object_str
from tests.networkle.knowledge_import_helpers import rollback_task, wait_task_terminal


@pytest.mark.asyncio
async def test_probe_import_llm_calls(
    networkle_client: AsyncClient,
    networkle_worker: object,
    unique_id: str,
    auth_headers_system: dict[str, str],
    mock_llm_redis,
    mock_llm_capture,
) -> None:
    _ = networkle_worker
    ns = f"g_probe_{unique_id}"
    marker = f"probe_{unique_id}"
    payload = analysis_output(
        note={"entity_type": "note", "name": marker, "description": "Graph import probe"},
        entities=[], relationships=[],
    )
    await mock_llm_redis([{"type": "text", "content": json.dumps(payload)}])
    # namespace через минимальный template
    tpl = f"tpl_{ns}"
    r = await networkle_client.post("/networkle/api/v1/namespaces/templates", json={"template_id": tpl, "name": tpl}, headers=auth_headers_system)
    assert r.status_code in (201, 409)
    for tid, tn in (("note", "Note"), ("task", "Task")):
        r = await networkle_client.post(f"/networkle/api/v1/namespaces/templates/{tpl}/types", json={"type_id": tid, "name": tn, "required_fields": {}, "optional_fields": {}, "namespace_ids": []}, headers=auth_headers_system)
        assert r.status_code in (201, 409), r.text
    r = await networkle_client.post("/networkle/api/v1/namespaces", json={"name": ns, "description": "probe", "template_id": tpl}, headers=auth_headers_system)
    assert r.status_code in (201, 409), r.text

    resp = await networkle_client.post("/networkle/api/v1/tasks/knowledge-import", json={
        "namespace": ns, "mode": "graph", "source_text": marker,
        "extract_entity_types": ["task"], "split_by_headings": False, "chunk_max_chars": 50000,
    }, headers=auth_headers_system)
    assert resp.status_code == 202, resp.text

    task_id = object_str(http_json(resp).get("task_id"), field="task_id")
    task = await wait_task_terminal(networkle_client, auth_headers_system, task_id, poll_sec=0.1)
    assert task.get("status") == "completed"
    try:
        # The single input chunk must reach MockLLM exactly once. Optional
        # background work is not a completion signal for this import.
        calls = await mock_llm_capture()
        prompts = [call["messages"] for call in calls if marker in json.dumps(call.get("messages"))]
        assert len(prompts) == 1, f"Expected one import prompt, got {len(prompts)} of {len(calls)}"
    finally:
        _ = await rollback_task(networkle_client, auth_headers_system, task_id)
