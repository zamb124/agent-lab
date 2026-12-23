"""Probe: какие LLM-вызовы делает knowledge import graph mode (memory-эра)."""
from __future__ import annotations

import json
import uuid

import pytest
from httpx2 import AsyncClient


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
    ns = f"g_probe_{uuid.uuid4().hex[:8]}"
    payload = {
        "note": {"entity_type": "note", "name": "n", "description": "d"},
        "entities": [],
        "relationships": [],
        "metadata": {},
    }
    await mock_llm_redis([
        {"type": "text", "content": json.dumps(payload)},
        {"type": "text", "content": json.dumps(payload)},
        {"type": "text", "content": json.dumps(payload)},
        {"type": "text", "content": json.dumps(payload)},
    ])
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
        "namespace": ns, "mode": "graph", "source_text": "probe text",
        "extract_entity_types": ["task"], "split_by_headings": False, "chunk_max_chars": 50000,
    }, headers=auth_headers_system)
    assert resp.status_code == 202, resp.text

    import asyncio
    for _ in range(60):
        await asyncio.sleep(1)
        calls = await mock_llm_capture()
        if len(calls) >= 2:
            break
    calls = await mock_llm_capture()
    print(f"\n=== LLM CALLS: {len(calls)} ===")
    for i, c in enumerate(calls):
        msgs = c.get("messages") or []
        first = ""
        for m in msgs:
            txt = m.get("text") or ""
            if txt:
                first = txt[:400]
                break
        has_mm = "mental_model" in json.dumps(c, ensure_ascii=False)
        print(f"--- call {i}: model={c.get('model')} mental_model_in_prompt={has_mm}")
        print(first[:350].replace("\n", " | "))
