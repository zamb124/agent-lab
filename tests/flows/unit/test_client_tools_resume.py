"""Resume-логика client-tools: закрытие припаркованной волны результатами или синтетикой."""

from __future__ import annotations

from types import SimpleNamespace

from apps.flows.src.runtime.a2a_messages import build_tool_result_message
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import ClientToolsInterrupt
from core.a2a.client_tools import (
    CLIENT_TOOL_USER_CANCELLED_CONTENT,
    ClientToolCallSpec,
    ClientToolResultItem,
)
from core.files.file_ref import FileRef


def _bare_runner() -> LlmNodeRunner:
    runner = object.__new__(LlmNodeRunner)
    runner.node_config = SimpleNamespace(node_id="node-1")
    return runner


def _state() -> ExecutionState:
    return ExecutionState(task_id="task-1", context_id="ctx-1", user_id="user-1", session_id="s:ctx-1")


def _spec(call_id: str, name: str = "local_read") -> ClientToolCallSpec:
    return ClientToolCallSpec(tool_call_id=call_id, name=name, arguments={"path": "a.txt"}, node_id="node-1")


def _tool_call_ids_in_messages(state: ExecutionState) -> list[str]:
    from apps.flows.src.runtime.runners.llm_runner import _get_message_metadata

    ids: list[str] = []
    for msg in state.messages:
        metadata = _get_message_metadata(msg)
        if isinstance(metadata.get("tool_call_id"), str):
            ids.append(metadata["tool_call_id"])
    return ids


def _result_contents(state: ExecutionState) -> dict[str, str]:
    from a2a.helpers.proto_helpers import get_message_text

    from apps.flows.src.runtime.runners.llm_runner import _get_message_metadata

    out: dict[str, str] = {}
    for msg in state.messages:
        metadata = _get_message_metadata(msg)
        if isinstance(metadata.get("tool_call_id"), str):
            out[metadata["tool_call_id"]] = get_message_text(msg)
    return out


class TestResumeWithResults:
    async def test_results_close_all_calls(self):
        state = _state()
        state.client_tool_results = [
            ClientToolResultItem(tool_call_id="c1", content="content-1"),
            ClientToolResultItem(tool_call_id="c2", content="content-2"),
        ]
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1"), _spec("c2", "local_grep")])
        runner = _bare_runner()
        await runner._handle_client_tools_resume(
            state, body, "", emitter=None, context_id="ctx-1", task_id="task-1"
        )
        ids = _tool_call_ids_in_messages(state)
        assert ids == ["c1", "c2"]
        contents = _result_contents(state)
        assert contents["c1"] == "content-1"
        assert contents["c2"] == "content-2"
        assert state.client_tool_results is None

    async def test_files_from_results_land_in_state_files(self):
        state = _state()
        ref = FileRef(
            file_id="file-1",
            url="/flows/api/v1/files/download/file-1",
            original_name="report.pdf",
            content_type="application/pdf",
            file_size=2048,
        )
        state.client_tool_results = [
            ClientToolResultItem(tool_call_id="c1", content="uploaded", files=[ref]),
        ]
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1", "local_upload_file")])
        runner = _bare_runner()
        await runner._handle_client_tools_resume(
            state, body, "", emitter=None, context_id="ctx-1", task_id="task-1"
        )
        file_ids = [f.file_id for f in state.files]
        assert "file-1" in file_ids

    async def test_partial_batch_gets_synthetic_for_missing(self):
        state = _state()
        state.client_tool_results = [ClientToolResultItem(tool_call_id="c1", content="done")]
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1"), _spec("c2")])
        runner = _bare_runner()
        await runner._handle_client_tools_resume(
            state, body, "", emitter=None, context_id="ctx-1", task_id="task-1"
        )
        contents = _result_contents(state)
        assert contents["c1"] == "done"
        assert contents["c2"] == CLIENT_TOOL_USER_CANCELLED_CONTENT


class TestTextTakeover:
    async def test_text_resume_cancels_wave_and_adds_user_message(self):
        state = _state()
        state.client_tool_results = None
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1"), _spec("c2")])
        runner = _bare_runner()
        await runner._handle_client_tools_resume(
            state, body, "не надо, просто расскажи", emitter=None, context_id="ctx-1", task_id="task-1"
        )
        contents = _result_contents(state)
        assert contents["c1"] == CLIENT_TOOL_USER_CANCELLED_CONTENT
        assert contents["c2"] == CLIENT_TOOL_USER_CANCELLED_CONTENT
        from a2a.helpers.proto_helpers import get_message_text

        user_texts = [
            get_message_text(msg)
            for msg in state.messages
            if get_message_text(msg) == "не надо, просто расскажи"
        ]
        assert user_texts, "user takeover text must be appended as a user message"

    async def test_takeover_not_duplicated_when_already_in_task(self):
        state = _state()
        from apps.flows.src.runtime.a2a_messages import build_user_message

        state.messages.append(
            build_user_message("тот же текст", "node-1", context_id="ctx-1", task_id="task-1")
        )
        before = len(state.messages)
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1")])
        runner = _bare_runner()
        await runner._handle_client_tools_resume(
            state, body, "тот же текст", emitter=None, context_id="ctx-1", task_id="task-1"
        )
        # +1 tool_result, но НЕ +1 user message (дубликат подавлен)
        assert len(state.messages) == before + 1


class TestIdempotency:
    async def test_already_written_result_not_duplicated(self):
        state = _state()
        state.messages.append(
            build_tool_result_message("c1", "pre-written", "node-1", context_id="ctx-1", task_id="task-1")
        )
        state.client_tool_results = [ClientToolResultItem(tool_call_id="c1", content="new")]
        before = len(state.messages)
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1")])
        runner = _bare_runner()
        await runner._handle_client_tools_resume(
            state, body, "", emitter=None, context_id="ctx-1", task_id="task-1"
        )
        assert len(state.messages) == before, "pre-written tool result must not be duplicated"

    async def test_interrupt_path_cleared(self):
        state = _state()
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1")])
        runner = _bare_runner()
        await runner._handle_client_tools_resume(
            state, body, "", emitter=None, context_id="ctx-1", task_id="task-1"
        )
        assert not state.interrupt_path

    async def test_empty_wave_is_noop_but_clears_state(self):
        state = _state()
        state.client_tool_results = [ClientToolResultItem(tool_call_id="zz", content="orphan")]
        body = ClientToolsInterrupt(question="q", calls=[_spec("c1")])
        runner = _bare_runner()
        await runner._handle_client_tools_resume(
            state, body, "", emitter=None, context_id="ctx-1", task_id="task-1"
        )
        contents = _result_contents(state)
        # орфанный результат zz не пишется — только закрытие c1 синтетикой
        assert "zz" not in contents
        assert contents["c1"] == CLIENT_TOOL_USER_CANCELLED_CONTENT
