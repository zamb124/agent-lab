"""Парковка волны pseudo-tools local_*: спек уходит в ClientToolsInterrupt."""

from __future__ import annotations

import pytest

from apps.flows.src.runtime.exceptions import FlowInterrupt
from apps.flows.src.runtime.tool_call_context import active_tool_call_context
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import ClientToolsInterrupt, InterruptKind
from apps.flows.tools.workspace import local_tools as lt
from core.clients.service_client import ServiceClientError
from core.context import require_context


def _state() -> ExecutionState:
    return ExecutionState(task_id="t", context_id="c", user_id=require_context().user.user_id, session_id="s:c")


async def _invoke(client, func, expected_name: str, **kwargs):
    state = _state()
    with active_tool_call_context(tool_name=expected_name, tool_call_id="call-42", node_id="node-1", state=state):
        with pytest.raises(FlowInterrupt) as exc_info:
            await func.with_dependencies((client,)).run(kwargs, state)
    body = exc_info.value.body
    assert isinstance(body, ClientToolsInterrupt)
    assert body.kind == InterruptKind.CLIENT_TOOLS
    assert len(body.calls) == 1
    spec = body.calls[0]
    assert spec.tool_call_id == "call-42"
    assert spec.node_id == "node-1"
    assert spec.name == expected_name
    return spec


@pytest.mark.usefixtures("signed_tool_actor")
class TestParkingContract:
    @pytest.mark.parametrize(
        ("func", "name", "kwargs"),
        [
            (lt.local_read, "local_read", {"path": "a.txt"}),
            (lt.local_write, "local_write", {"path": "a.txt", "content": "x"}),
            (lt.local_edit, "local_edit", {"path": "a.txt", "search_text": "a", "replacement_text": "b"}),
            (lt.local_glob, "local_glob", {"pattern": "**/*.py"}),
            (lt.local_grep, "local_grep", {"pattern": "needle"}),
            (lt.local_shell, "local_shell", {"command": "echo hi"}),
            (lt.local_upload_file, "local_upload_file", {"path": "doc.pdf"}),
            (lt.local_list_dir, "local_list_dir", {}),
            (lt.local_move, "local_move", {"from": "a", "to": "b"}),
            (lt.local_delete, "local_delete", {"path": "a.txt"}),
            (lt.local_mkdir, "local_mkdir", {"path": "newdir"}),
            (lt.local_download_file, "local_download_file", {"file_id": "f-1", "path": "out.bin"}),
        ],
    )
    async def test_tool_parks_wave(self, sandbox_client, func, name, kwargs):
        spec = await _invoke(sandbox_client, func, name, **kwargs)
        assert spec.arguments, f"{name}: arguments must not be empty"

    async def test_arguments_carry_wire_names(self, sandbox_client):
        spec = await _invoke(sandbox_client, lt.local_move, "local_move", **{"from": "a.txt", "to": "b.txt"})
        assert spec.arguments["from"] == "a.txt"
        assert spec.arguments["to"] == "b.txt"

    async def test_edit_carries_replace_all(self, sandbox_client):
        spec = await _invoke(sandbox_client,
            lt.local_edit, "local_edit", path="a.txt", search_text="x", replacement_text="y", replace_all=True
        )
        assert spec.arguments["replace_all"] is True

    async def test_shell_carries_timeout_and_readonly(self, sandbox_client):
        spec = await _invoke(sandbox_client, lt.local_shell, "local_shell", command="ls", timeout_seconds=30, read_only=True)
        assert spec.arguments["timeout_seconds"] == 30
        assert spec.arguments["read_only"] is True

    async def test_question_present(self, sandbox_client):
        state = _state()
        with active_tool_call_context(tool_name="local_read", tool_call_id="c", node_id="n", state=state):
            with pytest.raises(FlowInterrupt) as exc_info:
                await lt.local_read.with_dependencies((sandbox_client,)).run({"path": "x"}, state)
        assert exc_info.value.body.question

    async def test_missing_context_is_rejected(self, sandbox_client):
        state = _state()
        with pytest.raises(ServiceClientError) as exc_info:
            await lt.local_read.with_dependencies((sandbox_client,)).run({"path": "x"}, state)
        assert exc_info.value.status_code == 400
        assert "source_node_id" in (exc_info.value.response_text or "")


class TestConfirmationFloors:
    @pytest.mark.parametrize(
        ("tool_obj", "floor"),
        [
            (lt.local_write, "preview"),
            (lt.local_edit, "preview"),
            (lt.local_mkdir, "preview"),
            (lt.local_move, "preview"),
            (lt.local_upload_file, "preview"),
            (lt.local_download_file, "preview"),
            (lt.local_shell, "approval"),
            (lt.local_delete, "approval"),
            (lt.local_read, "none"),
            (lt.local_glob, "none"),
            (lt.local_grep, "none"),
            (lt.local_list_dir, "none"),
        ],
    )
    def test_floor(self, tool_obj, floor):
        assert tool_obj.confirmation_floor == floor

    def test_workspace_tag(self):
        for obj in [
            lt.local_read, lt.local_write, lt.local_edit, lt.local_glob, lt.local_grep,
            lt.local_shell, lt.local_upload_file, lt.local_list_dir, lt.local_move,
            lt.local_delete, lt.local_mkdir, lt.local_download_file,
        ]:
            assert "workspace" in obj.tags


class TestWorkspaceAgentBundle:
    def test_workspace_agent_exposes_all_twelve_local_tools(self):
        """Workspace Agent — flagship desktop flow: весь набор local_* доступен без ручной сборки."""
        import json
        from pathlib import Path

        flow_json = Path("apps/flows/bundles/workspace_agent/flow.json")
        data = json.loads(flow_json.read_text(encoding="utf-8"))
        tools = data["nodes"]["main"]["tools"]
        expected = {
            "local_read",
            "local_write",
            "local_edit",
            "local_glob",
            "local_grep",
            "local_shell",
            "local_upload_file",
            "local_download_file",
            "local_mkdir",
            "local_delete",
            "local_move",
            "local_list_dir",
        }
        assert expected.issubset(set(tools)), (
            f"workspace_agent потерял local tools: missing={sorted(expected - set(tools))}"
        )
