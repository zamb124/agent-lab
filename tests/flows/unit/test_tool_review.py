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
from core.types import JsonObject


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


@pytest.mark.asyncio
async def test_review_only_accepts_current_action(state: ExecutionState) -> None:
    tool = builtin_tools()["mail_send"]
    call = LLMToolCall(id="send", name=tool.name, arguments={"subject": "Agenda"})
    spec = await review_request(tool, call, state, "main")
    assert spec is not None
    reply = ClientToolResultItem(
        tool_call_id=call.id, outcome=ClientToolOutcome.OK, output=str(spec.arguments["decision_id"]),
    )
    cancelled = ClientToolOutcome.CANCELLED
    assert await review_decision(spec, call, tool, state, "main") == cancelled
    state.client_tool_results = [reply]
    assert await review_decision(spec, call, tool, state, "main") == ClientToolOutcome.OK
    assert await review_decision(spec, call, tool, state, "other") == cancelled
    newer = await review_request(tool, call, state, "main")
    assert newer is not None
    assert await review_decision(newer, call, tool, state, "main") == cancelled
    for attr in ("user_id", "task_id", "branch_id"):
        changed = state.model_copy(update={attr: "changed"})
        assert await review_decision(spec, call, tool, changed, "main") == cancelled
    assert await review_decision(spec, call, builtin_tools()["mail_save_draft"], state, "main") == cancelled
    call.arguments["subject"] = "Unrelated"
    assert await review_decision(spec, call, tool, state, "main") == cancelled


@pytest.mark.asyncio
async def test_rejection_duplicates_and_attachments(state: ExecutionState) -> None:
    tool = builtin_tools()["delete_file"]
    call = LLMToolCall(id="delete", name=tool.name, arguments={"file_id": "draft"})
    spec = await review_request(tool, call, state, "main")
    assert spec is not None
    state.client_tool_results = [ClientToolResultItem(tool_call_id=call.id, outcome=ClientToolOutcome.REJECTED)]
    assert await review_decision(spec, call, tool, state, "main") == ClientToolOutcome.REJECTED
    reply = ClientToolResultItem(
        tool_call_id=call.id, outcome=ClientToolOutcome.OK, output=str(spec.arguments["decision_id"]),
    )
    state.client_tool_results = [reply, reply]
    assert await review_decision(spec, call, tool, state, "main") == ClientToolOutcome.CANCELLED
    file = FileRef(file_id="other", original_name="other.txt", content_type="text/plain", file_size=4)
    state.client_tool_results = [reply.model_copy(update={"files": [file]})]
    assert await review_decision(spec, call, tool, state, "main") == ClientToolOutcome.CANCELLED


@pytest.mark.asyncio
async def test_masked_preview_preserves_server_input(state: ExecutionState) -> None:
    tool = builtin_tools()["mail_send"]
    call = LLMToolCall(id="send", name=tool.name, arguments={"items": [{"api_key": "do-not-show"}]})
    spec = await review_request(tool, call, state, "main")
    assert spec is not None
    assert "do-not-show" not in spec.model_dump_json()
    assert call.arguments == {"items": [{"api_key": "do-not-show"}]}
    assert spec.arguments["fields"] == {"items": [{"api_key": "***"}]}


@pytest.mark.parametrize("name", ["local_shell", "networkle_memory_import", "wiki_get_page"])
@pytest.mark.asyncio
async def test_other_paths_do_not_prompt(state: ExecutionState, name: str) -> None:
    call = LLMToolCall(id="other", name=name)
    assert await review_request(builtin_tools()[name], call, state, "main") is None


@pytest.mark.parametrize(("arguments", "writes"), [
    ({}, False),
    ({"table_name": "orders", "columns": []}, False),
    ({"columns": [{"name": "item"}]}, False),
    ({"table_name": "orders", "columns": [{"name": "item"}]}, True),
])
@pytest.mark.asyncio
async def test_review_table_schema_only_when_changing_columns(
    state: ExecutionState, arguments: JsonObject, writes: bool,
) -> None:
    tool = builtin_tools()["tables_schema"]
    call = LLMToolCall(id="schema", name=tool.name, arguments={"file_id": "table", **arguments})
    assert (await review_request(tool, call, state, "main") is not None) is writes


@pytest.mark.asyncio
async def test_review_image_edit_skips_cached_crops(state: ExecutionState) -> None:
    tool = builtin_tools()["files_locate_image_regions"]
    source: JsonObject = {"file_id": "page", "page": 0}
    cached: JsonObject = {"photo": {**source, "already_cropped": True}}
    call = LLMToolCall(id="crop", name=tool.name, arguments={"sections": [{"items": [cached]}]})
    assert await review_request(tool, call, state, "main") is None
    call.arguments["sections"] = [{"items": [cached, {"photo": source}]}]
    assert await review_request(tool, call, state, "main") is not None


@pytest.mark.asyncio
async def test_named_target_is_bound_to_matching_file_and_confirmation(state: ExecutionState) -> None:
    tool = builtin_tools()["delete_file"]
    call = LLMToolCall(id="delete", name=tool.name, arguments={"file_id": "draft"})
    file = FileRef(file_id="draft", original_name="Бюджет.xlsx", content_type="application/octet-stream", file_size=7)
    state.files = [file.model_copy(update={"file_id": "unrelated", "original_name": "Другой файл"}), file]
    spec = await review_request(tool, call, state, "main")
    assert spec is not None
    assert spec.arguments["targets"] == {"file_id": "Бюджет.xlsx"}
    assert spec.arguments["fields"] == call.arguments == {"file_id": "draft"}
    state.client_tool_results = [ClientToolResultItem(
        tool_call_id=call.id, outcome=ClientToolOutcome.OK, output=str(spec.arguments["decision_id"]),
    )]
    assert await review_decision(spec, call, tool, state, "main") == ClientToolOutcome.OK
    state.files = [file.model_copy(update={"original_name": "Итог.xlsx"})]
    assert await review_decision(spec, call, tool, state, "main") == ClientToolOutcome.CANCELLED
    state.files = []
    assert await review_decision(spec, call, tool, state, "main") == ClientToolOutcome.CANCELLED
    missing = await review_request(tool, call, state, "main")
    assert missing is not None and "targets" not in missing.arguments
    assert missing.arguments["fields"] == {"file_id": "draft"}
