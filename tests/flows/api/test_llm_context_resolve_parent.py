"""HTTP contract: POST /flows/api/v1/llm-context/resolve-parent."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.flows.src.models.resource import ResourceDefinition, ResourceType
from core.llm_context.preview import ContextEstimate
from core.types import JsonObject


@pytest.mark.asyncio
async def test_resolve_parent_returns_platform_defaults(client, unique_id):
    _ = unique_id
    response = await client.post(
        "/flows/api/v1/llm-context/resolve-parent",
        json={
            "llm_context_resource_key": None,
            "flow_resources": {},
            "node_resources": {},
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["resolved"], dict)
    assert isinstance(body["profiles"], list)
    assert len(body["profiles"]) > 0
    assert isinstance(body["budgets"], list)
    assert len(body["budgets"]) > 0
    assert isinstance(body["resolved"].get("profile"), str)
    assert body["resolved"]["profile"] in body["profiles"]
    assert "mode" in body["resolved"]
    assert "compaction" in body["resolved"]
    assert "cache" in body["resolved"]
    assert "retrieval" in body["resolved"]
    assert "budget" in body["resolved"]


@pytest.mark.asyncio
async def test_resolve_parent_applies_inline_resource(client, unique_id):
    response = await client.post(
        "/flows/api/v1/llm-context/resolve-parent",
        json={
            "llm_context_resource_key": "ctx",
            "flow_resources": {
                "ctx": {
                    "resource_type": "llm_context",
                    "config": {
                        "mode": "agent",
                        "retrieval": {"mode": "hybrid", "top_k": 17},
                    },
                },
            },
            "node_resources": {},
        },
    )
    assert response.status_code == 200, response.text
    resolved = response.json()["resolved"]
    assert resolved["mode"] == "agent"
    assert resolved["retrieval"]["mode"] == "hybrid"
    assert resolved["retrieval"]["top_k"] == 17


@pytest.mark.asyncio
async def test_resolve_parent_applies_shared_resource(client, unique_id, di):
    resource_id = f"llm_ctx_{unique_id}"
    definition = ResourceDefinition(
        resource_id=resource_id,
        resource_type=ResourceType.LLM_CONTEXT,
        name="Ctx",
        config={"compaction": "force", "retrieval": {"mode": "off", "top_k": 3}},
    )
    await ResourceDefinition.set(definition)
    try:
        response = await client.post(
            "/flows/api/v1/llm-context/resolve-parent",
            json={
                "llm_context_resource_key": "ctx",
                "flow_resources": {
                    "ctx": {"resource_id": resource_id},
                },
                "node_resources": {},
            },
        )
        assert response.status_code == 200, response.text
        resolved = response.json()["resolved"]
        assert resolved["compaction"] == "force"
        assert resolved["retrieval"]["mode"] == "off"
        assert resolved["retrieval"]["top_k"] == 3
    finally:
        await ResourceDefinition.delete_by_id(ResourceDefinition.resource_row_id_for_active_company(resource_id))


@pytest.mark.asyncio
async def test_resolve_parent_unknown_key_is_400(client, unique_id):
    _ = unique_id
    response = await client.post(
        "/flows/api/v1/llm-context/resolve-parent",
        json={
            "llm_context_resource_key": "missing_ctx",
            "flow_resources": {},
            "node_resources": {},
        },
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_resolve_parent_empty_key_matches_runtime_auto_inference(client, unique_id):
    """Без явного ключа предпросмотр использует единственный ресурс контекста графа."""
    _ = unique_id
    with_key = await client.post(
        "/flows/api/v1/llm-context/resolve-parent",
        json={
            "llm_context_resource_key": "ctx",
            "flow_resources": {
                "ctx": {
                    "resource_type": "llm_context",
                    "config": {"mode": "agent", "retrieval": {"mode": "hybrid", "top_k": 99}},
                },
            },
            "node_resources": {},
        },
    )
    without_key = await client.post(
        "/flows/api/v1/llm-context/resolve-parent",
        json={
            "llm_context_resource_key": None,
            "flow_resources": {
                "ctx": {
                    "resource_type": "llm_context",
                    "config": {"mode": "agent", "retrieval": {"mode": "hybrid", "top_k": 99}},
                },
            },
            "node_resources": {},
        },
    )
    assert with_key.status_code == 200
    assert without_key.status_code == 200
    assert with_key.json()["resolved"]["retrieval"]["top_k"] == 99
    assert without_key.json()["resolved"] == with_key.json()["resolved"]


@pytest.mark.asyncio
async def test_synthetic_context_estimate_does_not_send_or_expose_history(client: AsyncClient) -> None:
    policy: JsonObject = {"profile": "compact", "summary": {"prompt": "private instructions"}}

    async def estimate(scenario: str, window: int = 4096) -> ContextEstimate:
        result = await client.post("/flows/api/v1/llm-context/estimate", json={
            "policy": policy, "window": 16384, "summary_window": window, "scenario": scenario,
        })
        assert result.status_code == 200, result.text
        assert "private instructions" not in result.text
        return ContextEstimate.model_validate(result.json())

    for requested in (600, 1500, 2048):
        result = await client.post("/flows/api/v1/llm-context/estimate", json={
            "policy": policy, "window": 4096, "summary_window": 4096, "scenario": "document",
            "requested_output": requested, "output_cap": 1536, "input_cap": 3000,
        })
        assert result.status_code == 200
        sample = ContextEstimate.model_validate(result.json())
        assert sample.output_limit == requested
        if requested > 1536:
            assert sample.issue == "output" and not sample.calls
        else:
            assert sample.input_limit == min(3000, 4096 - requested) - 256
    document = await estimate("document")
    assert document.after is not None
    assert document.after <= document.input_limit < document.before
    assert document.calls > 1 and document.schemas > 0
    policy["document_strategy"] = "whole"
    assert (await estimate("document")).issue == "input"
    policy["document_strategy"] = "auto"
    policy["document_max_calls"] = 1
    assert (await estimate("document")).issue == "calls"
    cleaned = await estimate("tools")
    assert cleaned.calls == 0 and cleaned.tool_changes > 0
    assert cleaned.after is not None
    assert cleaned.after < cleaned.input_limit < cleaned.before
    chat = await estimate("chat")
    assert chat.calls > 1 and chat.summarized + chat.retained == 57
    assert chat.applied == ["history"] and chat.omitted == 0
    assert (await estimate("chat", 512)).issue == "prompt"
    assert (await estimate("chat", 1024)).issue == "calls"
    assert (await estimate("file")).issue == "input"
    policy["compaction"] = "off"
    assert (await estimate("chat")).after == chat.before + chat.memory
    policy["rules"] = []
    assert (await estimate("tools")).issue == "input"


@pytest.mark.asyncio
async def test_company_draft_inherits_without_persisting_or_unlocking(client):
    url = "/flows/api/v1/llm-context/resolve-parent"
    original = (await client.post(url, json={})).json()["resolved"]
    draft = {
        "profile": "compact", "lock_summary_model": True, "summary": {"model": "company", "keep_last_messages": 13},
        "flow_overrides": {"demo": {"summary": {"model": "current"}}},
    }
    result = await client.post(url, json={"company_draft": draft, "flow_id": "demo"})
    assert result.status_code == 200 and result.json()["model_locked"]
    assert result.json()["resolved"]["origins"] == {"model": "company", "keep_last_messages": "company"}
    summary = result.json()["resolved"]["summary"]
    assert summary["model"] == "company" and summary["keep_last_messages"] == 13
    assert (await client.post(url, json={})).json()["resolved"] == original
    assert (await client.post(url, json={"company_draft": {"profile": "missing"}})).status_code == 400
