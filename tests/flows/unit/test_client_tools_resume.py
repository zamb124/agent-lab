"""Resume-логика client-tools: закрытие припаркованной волны результатами или синтетикой."""

from __future__ import annotations

from a2a.helpers.proto_helpers import get_message_text

from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig
from apps.flows.src.runtime.a2a_messages import build_tool_result_message, build_user_message
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import ClientToolsInterrupt
from apps.flows.src.streaming.memory import InMemoryEmitter
from core.a2a.client_tools import (
    CLIENT_TOOL_CANCELLED_CONTENT,
    CLIENT_TOOL_REJECTED_CONTENT,
    CLIENT_TOOL_USER_CANCELLED_CONTENT,
    ClientToolCallSpec,
    ClientToolOutcome,
    ClientToolResultItem,
)
from core.a2a.codec import mapping_from_struct
from core.files.file_ref import FileRef


def _bare_runner() -> LlmNodeRunner:
    runner = object.__new__(LlmNodeRunner)
    runner.node_config = NodeConfig(node_id="node-1", node_type=NodeType.LLM_NODE, name="Node 1")
    return runner


def _state() -> ExecutionState:
    return ExecutionState(task_id="task-1", context_id="ctx-1", user_id="user-1", session_id="s:ctx-1")


def _spec(call_id: str, name: str = "local_read") -> ClientToolCallSpec:
    return ClientToolCallSpec(tool_call_id=call_id, name=name, arguments={"path": "a.txt"}, node_id="node-1")


def test_workspace_binding_is_explicit_only_for_local_desktop_actions() -> None:
    call = _spec("read")
    web = call.for_executor(device_name=None, workspace_revision=None)
    assert web.model_dump(mode="json")["workspace_revision"] == "on_device"
    assert call.for_executor(device_name="pc", workspace_revision="unbound").workspace_revision == "unbound"
    assert call.for_executor(device_name="ide", workspace_revision=None).workspace_revision is None
    browser = _spec("other", "editor_update")
    assert browser.for_executor(device_name="pc", workspace_revision="unbound") is browser
    assert call.workspace_revision is None


def _ok(call_id: str, output: str, files: list[FileRef] | None = None) -> ClientToolResultItem:
    return ClientToolResultItem(
        tool_call_id=call_id,
        outcome=ClientToolOutcome.OK,
        output=output,
        files=files if files is not None else [],
    )


def _tool_call_ids_in_messages(state: ExecutionState) -> list[str]:
    ids: list[str] = []
    for msg in state.messages:
        metadata = mapping_from_struct(msg.metadata) if msg.HasField("metadata") else {}
        tool_call_id = metadata.get("tool_call_id")
        if isinstance(tool_call_id, str):
            ids.append(tool_call_id)
    return ids


def _result_contents(state: ExecutionState) -> dict[str, str]:
    out: dict[str, str] = {}
    for msg in state.messages:
        metadata = mapping_from_struct(msg.metadata) if msg.HasField("metadata") else {}
        tool_call_id = metadata.get("tool_call_id")
        if isinstance(tool_call_id, str):
            out[tool_call_id] = get_message_text(msg)
    return out


async def _resume(state: ExecutionState, body: ClientToolsInterrupt, user_content: str = "") -> None:
    runner = _bare_runner()
    runner._session_emitter = InMemoryEmitter(state)
    await runner._handle_client_tools_resume(
        state, body, user_content, emitter=None, context_id="ctx-1", task_id="task-1"
    )


async def test_same_text_in_two_turns_is_distinct_but_replay_is_idempotent() -> None:
    state = _state()
    runner = _bare_runner()
    state.turn_input_message_id = "turn-1"
    assert await runner._append_user_turn(state, "Да", "node-1")
    assert not await runner._append_user_turn(state, "Да", "node-1")
    state.turn_input_message_id = "turn-2"
    assert await runner._append_user_turn(state, "Да", "node-1")
    assert [message.message_id for message in state.messages] == ["turn-1", "turn-2"]


class TestResumeWithResults:
    async def test_results_close_all_calls(self) -> None:
        state = _state()
        state.client_tool_results = [_ok("c1", "content-1"), _ok("c2", "content-2")]
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1"), _spec("c2", "local_grep")])

        await _resume(state, body)

        assert _tool_call_ids_in_messages(state) == ["c1", "c2"]
        assert _result_contents(state) == {"c1": "content-1", "c2": "content-2"}
        assert state.client_tool_results is None

    async def test_outcomes_render_server_text_for_llm(self) -> None:
        """Клиент шлёт исход вызова; текст tool_result для LLM пишет сервер."""
        state = _state()
        state.client_tool_results = [
            _ok("c1", "file body"),
            ClientToolResultItem(tool_call_id="c2", outcome=ClientToolOutcome.ERROR, output="no such file"),
            ClientToolResultItem(tool_call_id="c3", outcome=ClientToolOutcome.REJECTED),
            ClientToolResultItem(tool_call_id="c4", outcome=ClientToolOutcome.CANCELLED),
        ]
        body = ClientToolsInterrupt(
            question="q",
            calls=[_spec("c1"), _spec("c2"), _spec("c3", "local_write"), _spec("c4", "local_shell")],
        )

        await _resume(state, body)

        assert _result_contents(state) == {
            "c1": "file body",
            "c2": "[error] no such file",
            "c3": CLIENT_TOOL_REJECTED_CONTENT,
            "c4": CLIENT_TOOL_CANCELLED_CONTENT,
        }

    async def test_files_from_results_land_in_state_files(self) -> None:
        state = _state()
        ref = FileRef(
            file_id="file-1",
            url="/flows/api/v1/files/download/file-1",
            original_name="report.pdf",
            content_type="application/pdf",
            file_size=2048,
        )
        state.client_tool_results = [_ok("c1", "uploaded", files=[ref])]
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1", "local_upload_file")])

        await _resume(state, body)

        assert [file_ref.file_id for file_ref in state.files] == ["file-1"]

    async def test_partial_batch_gets_synthetic_for_missing(self) -> None:
        state = _state()
        state.client_tool_results = [_ok("c1", "done")]
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1"), _spec("c2")])

        await _resume(state, body)

        assert _result_contents(state) == {"c1": "done", "c2": CLIENT_TOOL_USER_CANCELLED_CONTENT}


class TestTextTakeover:
    async def test_text_resume_cancels_wave_and_adds_user_message(self) -> None:
        state = _state()
        state.client_tool_results = None
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1"), _spec("c2")])

        await _resume(state, body, "не надо, просто расскажи")

        assert _result_contents(state) == {
            "c1": CLIENT_TOOL_USER_CANCELLED_CONTENT,
            "c2": CLIENT_TOOL_USER_CANCELLED_CONTENT,
        }
        user_texts = [
            get_message_text(msg)
            for msg in state.messages
            if get_message_text(msg) == "не надо, просто расскажи"
        ]
        assert user_texts == ["не надо, просто расскажи"]

    async def test_takeover_not_duplicated_when_already_in_task(self) -> None:
        state = _state()
        state.turn_input_message_id = "m-1"
        state.messages.append(
            build_user_message("тот же текст", "node-1", context_id="ctx-1", task_id="task-1", message_id="m-1")
        )
        before = len(state.messages)
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1")])

        await _resume(state, body, "тот же текст")

        # +1 tool_result, но не +1 user message: дубликат подавлен.
        assert len(state.messages) == before + 1


class TestIdempotency:
    async def test_already_written_result_not_duplicated(self) -> None:
        state = _state()
        state.messages.append(
            build_tool_result_message("c1", "pre-written", "node-1", context_id="ctx-1", task_id="task-1")
        )
        state.client_tool_results = [_ok("c1", "new")]
        before = len(state.messages)
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1")])

        await _resume(state, body)

        assert len(state.messages) == before, "pre-written tool result must not be duplicated"

    async def test_interrupt_path_cleared(self) -> None:
        state = _state()
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1")])

        await _resume(state, body)

        assert state.interrupt_path == []

    async def test_orphan_result_is_dropped_and_wave_closed(self) -> None:
        state = _state()
        state.client_tool_results = [_ok("zz", "orphan")]
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1")])

        await _resume(state, body)

        # Орфанный результат zz не пишется — только закрытие c1 синтетикой.
        assert _result_contents(state) == {"c1": CLIENT_TOOL_USER_CANCELLED_CONTENT}
