"""Contract tests for the program copied into a flow."""

import asyncio
from time import process_time

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.runners.capability_context import capability_execution_context
from apps.flows.src.runners.tool_manifest import program_bindings, program_scope, scoped_program
from apps.flows.src.runtime.agent_skill_runtime import merge_tools_by_name
from apps.flows.src.tools.code_tool import CodeTool
from apps.flows.src.tools.programs import (
    direct_operation,
    snapshot_tool,
    tool_source,
    tool_template,
)
from apps.flows.tools.builtin_catalog import builtin_tools
from core.capabilities import CAPABILITY_LANGUAGES, verify_execution_context
from core.types import JsonObject, JsonValue
from tests.flows.fixtures.state import workflow_state


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
def test_only_exact_public_forwarders_can_skip_the_guest(language: str) -> None:
    for name, operation in builtin_tools().items():
        code = tool_source(name, language)
        expected = name if operation.listed_in_platform_tool_docs else None
        assert direct_operation(code, language, "run") == expected
        assert direct_operation(code, language, None) == expected
        assert direct_operation(code, language, "other") is None
        assert direct_operation(code + " ", language, "run") is None
        assert direct_operation(code.rstrip(), language, "run") is None
    assert direct_operation(tool_source("my_company_tool", language), language, "run") is None


def test_warm_lookup_cost_for_all_sdk_languages() -> None:
    public = [name for name, tool in builtin_tools().items() if tool.listed_in_platform_tool_docs]
    assert public
    cases = [(tool_source(name, lang), lang, name) for name in public for lang in CAPABILITY_LANGUAGES]
    for code, language, name in cases:
        assert direct_operation(code, language, "run") == name
    # Interleave the entire catalog to catch per-call regeneration and cache eviction.
    # Measure CPU time so a delayed CI worker doesn't affect the result.
    start = process_time()
    for _ in range(100):
        for code, language, name in cases:
            assert direct_operation(code, language, "run") == name
    assert process_time() - start < 0.5


def test_catalog_is_copied_by_value_without_database_identity() -> None:
    for name, operation in builtin_tools().items():
        original = tool_template(operation)
        document = original.document()
        assert not {"tool_row_id", "company_id", "program_id", "builtin", "sdk_operation"} & document.keys()
        assert ToolReference.model_validate(document).document() == document
        assert original.effective_parameters_schema() == operation.parameters
        if not operation.listed_in_platform_tool_docs:
            assert original.code is None
            continue
        assert original.code == tool_source(name)
        assert original.entrypoint == "run"
        assert original.output_schema == operation.output_schema
        assert original.parameters_schema is not operation.parameters
        first = original.with_overrides({"tool_id": "renamed", "program_id": "a" * 64})
        second = original.document()
        assert "program_id" not in first
        assert first["tool_id"] == "renamed"
        assert first["parameters_schema"] is not second["parameters_schema"]
        assert second["tool_id"] == name


async def test_aliases_do_not_select_or_replace_the_source(di: FlowsDi) -> None:
    original_snapshot = await snapshot_tool({"tool_id": "ask_user"})
    alias = {**original_snapshot, "tool_id": "ask_customer"}
    edited = {**original_snapshot, "code": "async def run(args, state):\n    return 'mine'\n"}
    assert await snapshot_tool(edited) == edited
    assert (await snapshot_tool({"tool_id": "ask_user"})) == original_snapshot
    forwarded = await di.tool_registry.materialize(alias)
    assert isinstance(forwarded, CodeTool)
    assert forwarded.name == "ask_customer"
    assert forwarded.direct is di.tool_registry.require_builtin("ask_user")
    assert forwarded.operation_name == "ask_user"
    local = await di.tool_registry.materialize(edited)
    assert isinstance(local, CodeTool)
    assert local.direct is None
    assert local.program.code == edited["code"]
    with pytest.raises(ValueError, match="parameters_schema"):
        _ = await snapshot_tool({"tool_id": "ask_user", "code": edited["code"]})
    with pytest.raises(ValueError, match="empty program"):
        _ = await snapshot_tool({**original_snapshot, "code": "  "})
    with pytest.raises(ValueError, match="requires 'code'"):
        _ = await di.tool_registry.materialize({"tool_id": "ask_user"})


async def test_skill_activation_cannot_shadow_an_edited_program(di: FlowsDi) -> None:
    template = await snapshot_tool({"tool_id": "ask_user"})
    same = await di.tool_registry.materialize(template)
    repeated = await di.tool_registry.materialize(template)
    assert merge_tools_by_name([same], [repeated]) == [same]
    for patch in ({"tool_id": "ask.user"}, {"code": "def run(args, state): return 1"}, {"permission": ["admin"]}):
        other = await di.tool_registry.materialize({**template, **patch})
        with pytest.raises(ValueError, match="Conflicting skill tool"):
            _ = merge_tools_by_name([same], [other])
        with pytest.raises(ValueError, match="Conflicting skill tool"):
            _ = merge_tools_by_name([same, other], [])


def _dependency(name: str, result: int, *children: JsonObject) -> JsonObject:
    return {
        "tool_id": name, "parameters_schema": {"type": "object", "properties": {}},
        "code": f"async def run(args, state):\\n    return {result}\\n",
        "program_id": "f" * 64, "tools": list(children),
    }


def test_private_dependencies_are_complete_bounded_and_unambiguous() -> None:
    leaf = _dependency("leaf", 17)
    assert "program_id" not in program_bindings([leaf])["leaf"]
    invalid: list[JsonValue] = [
        [leaf, leaf], [_dependency("ask_user", 12)], [_dependency("ask-user", 12)], [_dependency("leaf", 1, leaf)],
        [_dependency("a-b", 1), _dependency("a_b", 2)], [{"tool_id": "no_code"}],
        [_dependency(f"d{i}", i) for i in range(101)],
    ]
    for entries in invalid:
        with pytest.raises(ValueError):
            _ = program_bindings(entries)


async def test_concurrent_program_scopes_are_private_and_released(
    di: FlowsDi, signed_tool_actor: str, unique_id: str,
) -> None:
    state = workflow_state(flow_id="test-agent", unique_id=unique_id, user_id=signed_tool_actor)
    context = capability_execution_context(state, allowed_capabilities=["tools.worker"])
    initial = verify_execution_context(context)
    bindings = program_bindings([_dependency("worker", 1)])
    denied = await di.sandbox_runner.manifest(allowed_capabilities=[], restrict_capabilities=True, bindings=bindings)
    assert not denied.capabilities
    allowed = await di.sandbox_runner.manifest(allowed_capabilities=initial.allowed_capabilities, bindings=bindings)
    assert [op.name for op in allowed.capabilities] == ["tools.worker"]
    redis = di.redis_client

    async def invoke(index: int, barrier: asyncio.Barrier) -> str:
        saved = program_bindings([_dependency("worker", index)])
        async with program_scope(redis, context, saved, 30) as scoped:
            claims = verify_execution_context(scoped)
            scope = claims.tool_scope
            assert scope and claims.model_copy(update={"tool_scope": None}) == initial
            _ = await barrier.wait()
            assert await scoped_program(redis, claims.company_id, scope, "worker") == saved["worker"]
            async with program_scope(redis, scoped, {}, 30) as child:
                assert verify_execution_context(child) == initial
        with pytest.raises(ValueError, match="No active program scope"):
            _ = await scoped_program(redis, claims.company_id, scope, "worker")
        return scope

    async with asyncio.timeout(15):
        for size in (1, 10, 50, 100):
            barrier = asyncio.Barrier(size)
            ids = await asyncio.gather(*(invoke(i, barrier) for i in range(size)))
            assert len(set(ids)) == size

    saved = program_bindings([_dependency("worker", 1)])
    scope: str | None = None
    with pytest.raises(asyncio.CancelledError):
        async with program_scope(redis, context, saved, 30) as scoped:
            scope = verify_execution_context(scoped).tool_scope
            with pytest.raises(ValueError, match="No active program scope"):
                _ = await scoped_program(redis, "other", scope, "worker")
            raise asyncio.CancelledError
    assert scope
    with pytest.raises(ValueError, match="No active program scope"):
        _ = await scoped_program(redis, initial.company_id, scope, "worker")
