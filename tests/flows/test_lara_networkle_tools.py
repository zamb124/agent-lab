"""
Интеграционные тесты Lara NETWORKLE tools: реальный ServiceClient -> NETWORKLE HTTP, без monkeypatch.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
import pytest_asyncio
from httpx2 import AsyncClient

from apps.flows.tools.networkle.networkle_tools import networkle_create_note
from core.context import reset_context, set_context
from core.models.context_models import Context
from core.types import (
    JsonObject,
    JsonValue,
    parse_json_object,
    require_json_array,
    require_json_object,
)
from core.ui_document.document import FlowUIActionPreview, FlowUIButton
from tests.fixtures.sandbox import BuiltinTool
from tests.flows._flow_ui import conversation_blocks
from tests.flows.fixtures.state import workflow_state
from tests.networkle.analysis_helpers import note_analysis_responses

pytestmark = [
    pytest.mark.timeout(120, func_only=True),
]


@pytest_asyncio.fixture
async def lara_networkle_tool_context(
    networkle_client: AsyncClient,
    auth_token_system: str,
    system_user_id: str,
    unique_id: str,
) -> AsyncIterator[Context]:
    from core.models.identity_models import Company, User

    _ = networkle_client
    _ = unique_id
    ctx = Context(
        user=User(user_id=system_user_id, name="Lara NETWORKLE tools"),
        active_company=Company(company_id="system", name="System"),
        auth_token=auth_token_system,
        channel="test",
        active_namespace="default",
        metadata={"user_id": system_user_id, "email": "test@example.com", "grps": []},
    )
    token = set_context(ctx)
    try:
        yield ctx
    finally:
        reset_context(token)


def _as_object(raw: JsonValue) -> JsonObject:
    if isinstance(raw, str):
        return parse_json_object(raw, "networkle.tool.result")
    return require_json_object(raw, "networkle.tool.result")


@pytest.mark.asyncio
async def test_networkle_create_note_tool_returns_blocks_for_chat(
    builtin_tool: BuiltinTool,
    networkle_service: str,
    networkle_client: AsyncClient,
    lara_networkle_tool_context: Context,
    unique_id: str,
    system_user_id: str,
) -> None:
    _ = networkle_service
    _ = networkle_client
    _ = lara_networkle_tool_context
    state = workflow_state(flow_id="lara", unique_id=unique_id, user_id=system_user_id)
    note_tool = builtin_tool(networkle_create_note.name)
    propose_raw = await note_tool.run(
        {
            "name": f"Lara note {unique_id}",
            "description": "Тело заметки для теста тула.",
            "mode": "propose",
        },
        state,
    )
    proposed = _as_object(propose_raw)
    preview, apply_button, reject_button = conversation_blocks(state)[-3:]
    assert isinstance(reject_button, FlowUIButton) and reject_button.action is not None
    assert reject_button.action.name == "reject_pending_action"
    assert isinstance(preview, FlowUIActionPreview)
    assert preview.block_id.startswith("networkle-note-preview-")
    assert isinstance(apply_button, FlowUIButton)
    assert apply_button.action is not None
    assert apply_button.action.name == "apply_pending_action"
    assert apply_button.action.payload["capability"] == "networkle.note"
    assert len({preview.block_id, apply_button.block_id, reject_button.block_id}) == 3
    for action in (apply_button.action, reject_button.action):
        assert action.payload["pending_action_id"] == proposed["pending_action_id"]
    raw = await note_tool.run(
        {
            "mode": "apply",
            "pending_action_id": proposed["pending_action_id"],
        },
        state,
    )
    data = _as_object(raw)
    assert isinstance(data.get("entity_id"), str) and data["entity_id"]
    types = [require_json_object(b).get("type") for b in require_json_array(data["blocks"])]
    assert "card" in types
    assert "actions" in types


@pytest.mark.asyncio
async def test_networkle_search_entities_tool(
    builtin_tool: BuiltinTool,
    networkle_service: str,
    networkle_client: AsyncClient,
    lara_networkle_tool_context: Context,
    unique_id: str,
    system_user_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    from tests.fixtures.networkle_test_setup import wait_for_networkle_semantic_search_hit

    _ = networkle_service
    _ = lara_networkle_tool_context
    marker = f"lara_tool_search_marker_{unique_id}"
    create = await networkle_client.post(
        "/networkle/api/v1/entities",
        json={
            "entity_type": "organization",
            "name": f"Org {unique_id}",
            "description": f"Описание для семантики. {marker} " + ("context " * 40),
            "namespace": "default",
        },
        headers=auth_headers_system,
    )
    assert create.status_code in (200, 201), create.text

    await wait_for_networkle_semantic_search_hit(
        networkle_client,
        auth_headers_system,
        query=marker,
        entity_type="organization",
        namespace="default",
    )

    state = workflow_state(flow_id="lara", unique_id=unique_id, user_id=system_user_id)
    raw = await builtin_tool("networkle_search_entities").run(
        {"query": marker, "entity_type": "organization", "namespace": "default", "limit": 5},
        state,
    )
    data = _as_object(raw)
    hits = require_json_array(data["hits"])
    assert hits
    hit = require_json_object(hits[0])
    assert hit.get("entity_id")
    desc = hit.get("description")
    if isinstance(desc, str) and len(desc) > 400:
        assert desc.endswith("…")
    assert any(require_json_object(b).get("type") == "table" for b in require_json_array(data["blocks"]))


@pytest.mark.real_taskiq
@pytest.mark.asyncio
async def test_networkle_analyze_note_text_tool_returns_blocks_for_chat(
    builtin_tool: BuiltinTool,
    networkle_service: str,
    networkle_client: AsyncClient,
    lara_networkle_tool_context: Context,
    unique_id: str,
    system_user_id: str,
    mock_llm_redis: Callable[[list[dict[str, str]]], Awaitable[None]],
    auth_headers_system: dict[str, str],
) -> None:
    _ = networkle_service
    _ = networkle_client
    _ = lara_networkle_tool_context
    _ = auth_headers_system
    note_title = f"Lara analyze {unique_id}"
    await mock_llm_redis(note_analysis_responses(note_title, f"Контакт {unique_id}"))

    state = workflow_state(flow_id="lara", unique_id=unique_id, user_id=system_user_id)
    note_tool = builtin_tool(networkle_create_note.name)
    create_propose_raw = await note_tool.run(
        {
            "name": note_title,
            "description": "Текст заметки для AI-анализа.",
            "mode": "propose",
        },
        state,
    )
    create_proposed = _as_object(create_propose_raw)
    create_raw = await note_tool.run(
        {
            "mode": "apply",
            "pending_action_id": create_proposed["pending_action_id"],
        },
        state,
    )
    created = _as_object(create_raw)
    note_id = created["entity_id"]
    assert isinstance(note_id, str) and note_id

    analyze_raw = await builtin_tool("networkle_analyze_note_text").run({"note_id": note_id}, state)
    analyzed = _as_object(analyze_raw)
    blocks_out = analyzed.get("blocks")
    assert isinstance(blocks_out, list) and len(blocks_out) >= 1

    ao = analyzed.get("analyze")
    assert isinstance(ao, dict), analyzed
    task_data_preview = ao.get("result_entities_count")
    entities_tool = ao.get("entities") or []
    assert isinstance(entities_tool, list) and len(entities_tool) >= 1, analyzed
    if task_data_preview is not None:
        assert isinstance(task_data_preview, int) and task_data_preview >= 1, analyzed


@pytest.mark.real_taskiq
@pytest.mark.asyncio
async def test_networkle_create_note_and_analyze_tool_chains(
    builtin_tool: BuiltinTool,
    networkle_service: str,
    networkle_client: AsyncClient,
    lara_networkle_tool_context: Context,
    unique_id: str,
    system_user_id: str,
    mock_llm_redis: Callable[[list[dict[str, str]]], Awaitable[None]],
    auth_headers_system: dict[str, str],
) -> None:
    _ = networkle_service
    _ = networkle_client
    _ = lara_networkle_tool_context
    _ = auth_headers_system
    note_title = f"Lara combo {unique_id}"
    await mock_llm_redis(note_analysis_responses(note_title, f"Контакт {unique_id}"))

    state = workflow_state(flow_id="lara", unique_id=unique_id, user_id=system_user_id)
    combo_raw = await builtin_tool("networkle_create_note_and_analyze").run(
        {
            "name": note_title,
            "description": "Полный текст для создания и анализа.",
        },
        state,
    )
    combo = _as_object(combo_raw)
    note_id = combo["entity_id"]
    assert isinstance(note_id, str) and note_id
    ao = combo.get("analyze")
    assert isinstance(ao, dict), combo
    entities_combo = ao.get("entities") or []
    assert isinstance(entities_combo, list) and len(entities_combo) >= 1, combo

    cnt = ao.get("result_entities_count")
    if cnt is not None:
        assert isinstance(cnt, int) and cnt >= 1, combo
