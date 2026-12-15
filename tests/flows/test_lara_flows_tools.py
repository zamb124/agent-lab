from __future__ import annotations

import json

import pytest
import pytest_asyncio

from apps.flows.di import FlowsDi
from apps.flows.src.models.enums import NodeType
from apps.flows.src.services.flows_client import FlowsClient
from apps.flows.src.services.tool_approval import ToolApprovalStore
from apps.flows.src.state import ExecutionState
from apps.flows.tools.flows.flows_editor_tools import (
    flows_get_node,
    flows_list_nodes,
    flows_patch_flow,
    flows_patch_node,
    flows_read_context,
)
from core.ui_document.document import FlowUIActionPreview, FlowUIActionResult, FlowUIButton
from tests.flows._flow_ui import conversation_block, conversation_blocks
from tests.flows.fixtures.editor_nodes import editor_scenario

pytestmark = [
    pytest.mark.timeout(90, func_only=True),
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
]


@pytest_asyncio.fixture
async def lara_flows_tool_context(auth_token_system, system_user_id):
    from core.context import set_context
    from core.models.context_models import Context
    from core.models.identity_models import Company, User

    ctx = Context(
        user=User(user_id=system_user_id, name="Lara Flows tools"),
        active_company=Company(company_id="system", name="System"),
        auth_token=auth_token_system,
        channel="test",
        active_namespace="default",
        metadata={"user_id": system_user_id, "email": "test@example.com", "grps": []},
    )
    set_context(ctx)
    return ctx


def _bound(tool, di: FlowsDi):
    return tool.with_dependencies(
        [
            di.sandbox_client,
            FlowsClient(
                lara_facade=di.lara_facade,
                tool_approval_store=ToolApprovalStore(di.node_constructor.redis_client),
                service_client=di.service_client,
            )
        ]
    )


def _tool_state(*, unique_id: str, system_user_id: str) -> ExecutionState:
    return ExecutionState(
        task_id=f"lara-flows-tool-{unique_id}",
        context_id=f"ctx-{unique_id}",
        user_id=system_user_id,
        session_id=f"lara-flows:ctx-{unique_id}",
    )


async def _create_test_flow(flows_client, unique_id: str, auth_headers_system: dict) -> str:
    flow_id = f"lara_flows_tool_{unique_id}"
    payload = {
        "flow_id": flow_id,
        "name": f"Lara Flows Tool {unique_id}",
        "description": "Flow for Lara flows tools tests",
        "entry": "main",
        "nodes": {
            "main": {
                "node_type": "llm_node",
                "name": "Main",
                "prompt": "Initial prompt",
                "tools": ["ask_user"],
            }
        },
        "edges": [{"from_node": "main", "to_node": None}],
        "variables": {},
        "tags": ["test", "lara"],
        "branches": {},
        "triggers": {},
        "resources": {},
    }
    response = await flows_client.post(
        "/flows/api/v1/flows/", json=payload, headers=auth_headers_system
    )
    assert response.status_code == 200, response.text
    return flow_id


@pytest.mark.asyncio
async def test_flows_read_context_returns_selected_node(
    flows_service,
    flows_client,
    auth_headers_system,
    lara_flows_tool_context,
    unique_id: str,
    system_user_id: str,
    di: FlowsDi,
) -> None:
    flow_id = await _create_test_flow(flows_client, unique_id, auth_headers_system)
    state = _tool_state(unique_id=unique_id, system_user_id=system_user_id)
    raw = await _bound(flows_read_context, di)._run_impl(
        {"flow_id": flow_id, "branch_id": "base", "node_id": "main"}, state
    )
    data = json.loads(raw)
    assert data["success"] is True
    assert data["flow_id"] == flow_id
    assert data["branch_id"] == "base"
    assert data["node_id"] == "main"
    assert data["node"]["prompt"] == "Initial prompt"
    assert "nodes" not in data["flow"]
    assert "edges" not in data["flow"]
    assert data["flow"]["entry"] == "main"
    assert "variables_keys" in data["flow"]
    assert isinstance(data["nodes_index"], list)
    assert any(item["node_id"] == "main" for item in data["nodes_index"])
    for item in data["nodes_index"]:
        assert "prompt" not in item
        assert "code" not in item


@pytest.mark.asyncio
async def test_flows_get_node_returns_single_node_without_graph(
    flows_service,
    flows_client,
    auth_headers_system,
    lara_flows_tool_context,
    unique_id: str,
    system_user_id: str,
    di: FlowsDi,
) -> None:
    flow_id = await _create_test_flow(flows_client, unique_id, auth_headers_system)
    state = _tool_state(unique_id=unique_id, system_user_id=system_user_id)
    raw = await _bound(flows_get_node, di)._run_impl(
        {"flow_id": flow_id, "branch_id": "base", "node_id": "main"}, state
    )
    data = json.loads(raw)
    assert data["success"] is True
    assert data["flow_id"] == flow_id
    assert data["branch_id"] == "base"
    assert data["node_id"] == "main"
    assert data["node"]["prompt"] == "Initial prompt"
    assert "flow" not in data
    assert "nodes_index" not in data


@pytest.mark.asyncio
async def test_flows_list_nodes_returns_index_without_prompt_bodies(
    flows_service,
    flows_client,
    auth_headers_system,
    lara_flows_tool_context,
    unique_id: str,
    system_user_id: str,
    di: FlowsDi,
) -> None:
    flow_id = await _create_test_flow(flows_client, unique_id, auth_headers_system)
    state = _tool_state(unique_id=unique_id, system_user_id=system_user_id)
    raw = await _bound(flows_list_nodes, di)._run_impl(
        {"flow_id": flow_id, "branch_id": "base"}, state
    )
    data = json.loads(raw)
    assert data["success"] is True
    assert data["flow_id"] == flow_id
    assert data["branch_id"] == "base"
    assert data["entry"] == "main"
    assert len(data["nodes"]) == 1
    assert data["nodes"][0]["node_id"] == "main"
    assert data["nodes"][0]["node_type"] == "llm_node"
    assert "prompt" not in data["nodes"][0]
    assert "ask_user" in data["nodes"][0]["tools"]


@pytest.mark.asyncio
async def test_flows_patch_node_confirm_first_apply_persists_flow(
    flows_service,
    flows_client,
    auth_headers_system,
    lara_flows_tool_context,
    unique_id: str,
    system_user_id: str,
    di: FlowsDi,
) -> None:
    flow_id = await _create_test_flow(flows_client, unique_id, auth_headers_system)
    state = _tool_state(unique_id=unique_id, system_user_id=system_user_id)
    updated_prompt = f"Updated prompt {unique_id}"
    patch_node = _bound(flows_patch_node, di)
    propose_raw = await patch_node._run_impl(
        {
            "flow_id": flow_id,
            "branch_id": "base",
            "node_id": "main",
            "patch_json": json.dumps({"prompt": updated_prompt}),
            "mode": "propose",
        },
        state,
    )
    proposed = json.loads(propose_raw)
    pending_action_id = proposed["pending_action_id"]
    assert proposed["success"] is True
    assert proposed["changed_fields"] == ["prompt"]
    assert "node_before" not in proposed and "node_after" not in proposed
    preview = conversation_block(state, f"flows-node-preview-{pending_action_id}")
    assert isinstance(preview, FlowUIActionPreview)
    assert preview.parameters["changes"]["prompt"] == updated_prompt
    apply_button = conversation_block(state, f"flows-node-preview-{pending_action_id}-apply")
    assert isinstance(apply_button, FlowUIButton)
    assert apply_button.action is not None
    assert apply_button.action.name == "apply_pending_action"
    assert apply_button.action.payload["pending_action_id"] == pending_action_id
    apply_raw = await patch_node._run_impl(
        {"mode": "apply", "pending_action_id": pending_action_id}, state
    )
    data = json.loads(apply_raw)
    assert data["success"] is True
    assert data["node_after"]["prompt"] == updated_prompt
    applied = conversation_blocks(state)[-1]
    assert isinstance(applied, FlowUIActionResult)
    assert applied.block_id == f"flows-node-apply-{pending_action_id}"
    assert applied.status == "success"
    flow_resp = await flows_client.get(
        f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system
    )
    assert flow_resp.status_code == 200, flow_resp.text
    assert flow_resp.json()["nodes"]["main"]["prompt"] == updated_prompt


@pytest.mark.asyncio
async def test_flows_patch_flow_propose_does_not_persist(
    flows_service,
    flows_client,
    auth_headers_system,
    lara_flows_tool_context,
    unique_id: str,
    system_user_id: str,
    di: FlowsDi,
) -> None:
    flow_id = await _create_test_flow(flows_client, unique_id, auth_headers_system)
    state = _tool_state(unique_id=unique_id, system_user_id=system_user_id)
    proposed_name = f"Proposed {unique_id}"
    raw = await _bound(flows_patch_flow, di)._run_impl(
        {"flow_id": flow_id, "patch_json": json.dumps({"name": proposed_name}), "mode": "propose"},
        state,
    )
    data = json.loads(raw)
    assert data["success"] is True
    assert data["changed_fields"] == ["name"]
    assert "action" not in data and "blocks" not in data
    assert isinstance(data.get("pending_action_id"), str) and data["pending_action_id"]
    preview = conversation_block(state, f"flows-flow-preview-{data['pending_action_id']}")
    assert isinstance(preview, FlowUIActionPreview)
    assert preview.parameters["flow_changes"]["name"] == proposed_name
    apply_button = conversation_block(
        state, f"flows-flow-preview-{data['pending_action_id']}-apply"
    )
    assert isinstance(apply_button, FlowUIButton)
    assert apply_button.action is not None
    assert apply_button.action.name == "apply_pending_action"
    assert apply_button.action.payload["pending_action_id"] == data["pending_action_id"]
    flow_resp = await flows_client.get(
        f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system
    )
    assert flow_resp.status_code == 200, flow_resp.text
    assert flow_resp.json()["name"] != proposed_name


@pytest.mark.asyncio
async def test_lara_reads_live_sdk_and_applies_reviewed_code(
    flows_service, flows_client, auth_headers_system, lara_flows_tool_context,
    unique_id: str, system_user_id: str, di: FlowsDi, sandbox_services,
) -> None:
    flow_id = f"lara_code_{unique_id}"
    url = f"/flows/api/v1/flows/{flow_id}"
    initial = "async def run(args, state):\n    return state\n"
    payload = {
        "flow_id": flow_id, "name": flow_id, "entry": "step",
        "nodes": {"step": {"node_type": "code", "language": "python", "code": initial}},
        "edges": [{"from_node": "step", "to_node": None}],
    }
    created = await flows_client.post("/flows/api/v1/flows/", json=payload, headers=auth_headers_system)
    assert created.status_code == 200, created.text
    try:
        state = _tool_state(unique_id=unique_id, system_user_id=system_user_id)
        target = {"flow_id": flow_id, "node_id": "step", "branch_id": "base"}
        reader = _bound(flows_get_node, di)
        before = json.loads(await reader._run_impl({**target, "sdk_namespace": "files"}, state))
        assert "files" in before["sdk"]["namespaces"]
        assert any(item["method"] == "create" and item["signature"] for item in before["sdk"]["methods"])
        code = "async def run(args, state):\n    state['result'] = state['value'] * 2\n    return state\n"
        patcher = _bound(flows_patch_node, di)
        proposed = json.loads(await patcher._run_impl(
            {**target, "mode": "propose", "patch_json": json.dumps({"code": code})}, state,
        ))
        action_id = proposed["pending_action_id"]
        preview = conversation_block(state, f"flows-node-preview-{action_id}")
        assert isinstance(preview, FlowUIActionPreview)
        assert "+    state['result']" in preview.parameters["changes"]["code"]
        unchanged = json.loads(await reader._run_impl(target, state))
        assert unchanged["node"] == before["node"]
        await patcher._run_impl({"mode": "apply", "pending_action_id": action_id}, state)
        after = json.loads(await reader._run_impl(target, state))
        assert after["node"]["code"] == code
        program_id = after["node"]["program_id"]
        assert program_id != before["node"]["program_id"]
        result = await flows_client.post("/flows/api/v1/code/execute", headers=auth_headers_system, json={
            "flow_id": flow_id, "node_type": "code", "node_config": {"program_id": program_id, "language": "python"},
            "state": {"value": 21},
        })
        assert result.json()["output_state"]["result"] == 42
    finally:
        await flows_client.delete(url, headers=auth_headers_system)


@pytest.mark.parametrize("kind", [node.value for node in NodeType])
async def test_lara_reviews_and_applies_typed_node_settings(
    kind: str, flows_service, flows_client, auth_headers_system, lara_flows_tool_context,
    unique_id: str, system_user_id: str, di: FlowsDi, sandbox_services,
) -> None:
    flow_id = f"settings_{kind}_{unique_id}"
    root = "/flows/api/v1/flows/"
    graphs, change = editor_scenario(kind, flow_id)
    created_ids = []

    async def create(payload: dict) -> None:
        response = await flows_client.post(root, json=payload, headers=auth_headers_system)
        assert response.status_code == 200, response.text
        created_ids.append(payload["flow_id"])

    try:
        for graph in graphs:
            await create(graph)
        state = _tool_state(unique_id=unique_id, system_user_id=system_user_id)
        target = {"flow_id": flow_id, "node_id": "step", "branch_id": "base"}
        reader = _bound(flows_get_node, di)
        patcher = _bound(flows_patch_node, di)

        async def read() -> dict:
            result = json.loads(await reader._run_impl(target, state))
            assert result["node"]["node_type"] == kind
            return result["node"]

        initial = await read()
        patch = {"name": f"Edited {kind}", **change}
        pending = json.loads(await patcher._run_impl(
            {**target, "mode": "propose", "patch_json": json.dumps(patch)}, state,
        ))
        assert pending["changed_fields"] == sorted(patch)
        assert await read() == initial
        applied = json.loads(await patcher._run_impl(
            {"mode": "apply", "pending_action_id": pending["pending_action_id"]}, state,
        ))
        assert applied["success"]
        saved = await read()
        assert {key: saved[key] for key in patch} == patch
    finally:
        for created_id in reversed(created_ids):
            await flows_client.delete(root + created_id, headers=auth_headers_system)
