"""Contract of a parked server action in the interactive Lara chat."""

from collections.abc import Iterator

import pytest

from apps.flows.src.services.tool_review import review_decision, review_request
from apps.flows.src.state import ExecutionState
from apps.flows.tools.builtin_catalog import builtin_tools
from core.a2a.client_tools import ClientToolOutcome, ClientToolResultItem
from core.clients.llm import LLMToolCall
from core.context import reset_context, set_context
from core.files.file_ref import FileRef
from core.models.context_models import Context
from core.models.identity_models import Company, User


@pytest.fixture
def state() -> Iterator[ExecutionState]:
    token = set_context(Context(
        user=User(user_id="owner", name="Owner"),
        active_company=Company(company_id="team", name="Team"),
        session_id="lara:thread", channel="test",
    ))
    try:
        yield ExecutionState(task_id="task", context_id="thread", user_id="owner", session_id="lara:thread")
    finally:
        reset_context(token)


def test_review_only_accepts_current_action(state: ExecutionState) -> None:
    tool = builtin_tools()["mail_send"]
    call = LLMToolCall(id="send", name=tool.name, arguments={"subject": "Agenda"})
    spec = review_request(tool, call, state, "main")
    assert spec is not None
    reply = ClientToolResultItem(
        tool_call_id=call.id, outcome=ClientToolOutcome.OK, output=str(spec.arguments["decision_id"]),
    )
    cancelled = ClientToolOutcome.CANCELLED
    assert review_decision(spec, call, tool, state, "main") == cancelled
    state.client_tool_results = [reply]
    assert review_decision(spec, call, tool, state, "main") == ClientToolOutcome.OK
    assert review_decision(spec, call, tool, state, "other") == cancelled
    newer = review_request(tool, call, state, "main")
    assert newer is not None
    assert review_decision(newer, call, tool, state, "main") == cancelled
    for attr in ("user_id", "task_id", "branch_id"):
        changed = state.model_copy(update={attr: "changed"})
        assert review_decision(spec, call, tool, changed, "main") == cancelled
    assert review_decision(spec, call, builtin_tools()["mail_save_draft"], state, "main") == cancelled
    call.arguments["subject"] = "Unrelated"
    assert review_decision(spec, call, tool, state, "main") == cancelled


def test_rejection_duplicates_and_attachments(state: ExecutionState) -> None:
    tool = builtin_tools()["delete_file"]
    call = LLMToolCall(id="delete", name=tool.name, arguments={"file_id": "draft"})
    spec = review_request(tool, call, state, "main")
    assert spec is not None
    state.client_tool_results = [ClientToolResultItem(tool_call_id=call.id, outcome=ClientToolOutcome.REJECTED)]
    assert review_decision(spec, call, tool, state, "main") == ClientToolOutcome.REJECTED
    reply = ClientToolResultItem(
        tool_call_id=call.id, outcome=ClientToolOutcome.OK, output=str(spec.arguments["decision_id"]),
    )
    state.client_tool_results = [reply, reply]
    assert review_decision(spec, call, tool, state, "main") == ClientToolOutcome.CANCELLED
    file = FileRef(file_id="other", original_name="other.txt", content_type="text/plain", file_size=4)
    state.client_tool_results = [reply.model_copy(update={"files": [file]})]
    assert review_decision(spec, call, tool, state, "main") == ClientToolOutcome.CANCELLED


def test_masked_preview_preserves_server_input(state: ExecutionState) -> None:
    tool = builtin_tools()["mail_send"]
    call = LLMToolCall(id="send", name=tool.name, arguments={"items": [{"api_key": "do-not-show"}]})
    spec = review_request(tool, call, state, "main")
    assert spec is not None
    assert "do-not-show" not in spec.model_dump_json()
    assert call.arguments == {"items": [{"api_key": "do-not-show"}]}
    assert spec.arguments["fields"] == {"items": [{"api_key": "***"}]}


@pytest.mark.parametrize("name", ["local_shell", "networkle_memory_import", "wiki_get_page"])
def test_other_paths_do_not_prompt(state: ExecutionState, name: str) -> None:
    call = LLMToolCall(id="other", name=name)
    assert review_request(builtin_tools()[name], call, state, "main") is None
