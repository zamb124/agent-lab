"""Контракт графа, который отправляется на живой стенд MegaFlow."""

from __future__ import annotations

import pytest

from tests.megaflow.compiler import Invocation, build_coverage_graph, order_invocations


def test_producer_order_and_terminal_edge_across_batches() -> None:
    create = Invocation("files.create", {}, produces="files.create")
    read = Invocation("files.get_bytes", {"file_id": ("state_ref", "files.create", "file_id")})
    remove = Invocation("files.delete", read.args, destructive=True)
    others = [Invocation(f"example.read_{i}", {}) for i in range(39)]
    ordered = order_invocations([remove, read, *others, create])
    assert ordered == [*others, create, read, remove]
    graph = build_coverage_graph(ordered, language="python")
    assert graph["entry"] == "cov_0"
    assert graph["edges"] == [
        {"from_node": "cov_0", "to_node": "cov_1"},
        {"from_node": "cov_1", "to_node": None},
    ]
    assert "files.create" in graph["nodes"]["cov_0"]["code"]
    assert "files.get_bytes" in graph["nodes"]["cov_1"]["code"]


def test_unresolved_dependencies_never_produce_a_partial_graph() -> None:
    first = Invocation("first", {"id": ("state_ref", "second", "id")})
    second = Invocation("second", {"id": ("state_ref", "first", "id")})
    with pytest.raises(ValueError, match="Unresolved invocation dependencies"):
        order_invocations([first, second])
    with pytest.raises(ValueError, match="Unresolved invocation dependencies"):
        order_invocations([first])
    with pytest.raises(ValueError, match="Unresolved invocation dependencies"):
        order_invocations([Invocation("remove", first.args, destructive=True)])
    with pytest.raises(ValueError, match="at least one node"):
        build_coverage_graph([], language="python")


def test_compiled_arguments_match_platform_contracts() -> None:
    from core.capabilities import CapabilityDefinition
    from core.capabilities.calendar_capabilities import MeetingWindow
    from core.clients.networkle_models import NetworkleDailySummaryArgs, NetworklePeriodSummaryArgs
    from core.ui_document.document import FlowUISuggestedPrompts
    from tests.megaflow.compiler import compile_invocations

    def spec(name: str, *fields: str) -> CapabilityDefinition:
        return CapabilityDefinition(
            name=name, title=name, description=name,
            input_schema={"required": list(fields), "properties": {key: {} for key in fields}},
        )

    file = spec("files.create", "original_name")
    file.input_schema["properties"] = {"original_name": {}, "content": {}}
    generated = compile_invocations([
        spec("calendar.list", "start_at", "end_at"),
        spec("channel.send_with_buttons", "buttons", "content"),
        file,
        spec("networkle.daily_summary", "date"),
        spec("networkle.period_summary", "date_from", "date_to"),
    ], manifest_url="https://sandbox.test/manifest")
    window, prompts, upload, day, span = generated.invocations
    daily = NetworkleDailySummaryArgs.model_validate(day.args)
    period = NetworklePeriodSummaryArgs.model_validate(span.args)
    assert period.date_from <= daily.date <= period.date_to
    interval = MeetingWindow.model_validate(window.args)
    assert interval.start_at < interval.end_at
    assert FlowUISuggestedPrompts(block_id="prompts", items=prompts.args["buttons"]).items
    assert upload.args["content"] and upload.args["original_name"]

    images = compile_invocations([
        spec("images.edit", "references", "prompt"),
        spec("images.generate", "prompt"),
    ], manifest_url="https://sandbox.test/manifest")
    ordered = order_invocations(images.invocations)
    assert [item.capability for item in ordered] == ["images.generate", "images.edit"]
    graph = build_coverage_graph(ordered, language="python")
    assert "'file_id': state.get('res_image_id')" in graph["nodes"]["cov_0"]["code"]

    contacts = compile_invocations([
        spec("networkle.create_entity", "entity_type", "name"),
        spec("networkle.merge_entities", "survivor_entity_id", "source_entity_id", "scalar_choices"),
    ], manifest_url="https://sandbox.test/manifest")
    first, duplicate, merge = order_invocations(contacts.invocations)
    assert contacts.covered_count == 2
    assert first.args["name"] != duplicate.args["name"]
    assert merge.args["source_entity_id"] != merge.args["survivor_entity_id"]


def test_table_operations_follow_their_own_file_and_inserted_row() -> None:
    from core.capabilities import CapabilityDefinition
    from core.capabilities.tables_capabilities import TablesCreateArgs
    from core.data_tables.models import TablesDeleteRowsArgs, TablesInsertArgs, TablesUpdateArgs
    from tests.megaflow.compiler import compile_invocations

    specs = [
        CapabilityDefinition(name=name, title=name, description=name, input_schema=model.model_json_schema())
        for name, model in (
            ("tables.delete_rows", TablesDeleteRowsArgs), ("tables.update", TablesUpdateArgs),
            ("tables.insert", TablesInsertArgs), ("tables.create", TablesCreateArgs),
        )
    ]
    inventory = compile_invocations(specs, manifest_url="https://sandbox.test/manifest")
    create, insert, update, delete = order_invocations(inventory.invocations)
    assert create.args["scope"] == "flow_session"
    assert create.args["tables"][0]["name"] == insert.args["table_name"]
    assert insert.args["file_id"] == ("state_ref", "tables.create", "table_file_id")
    assert update.args["row_id"] == ("state_ref", "tables.insert", "row_id")
    assert delete.args["row_ids"] == [update.args["row_id"]]
    graph = build_coverage_graph([create, insert, update, delete], language="python")
    code = graph["nodes"]["cov_0"]["code"]
    assert "('file_id',)" in code and "('row_ids',))[0]" in code


def test_codegen_supplies_a_pure_function_without_an_llm_task() -> None:
    from core.capabilities import CapabilityDefinition
    from core.capabilities.codegen import SandboxCodegenCapabilityArgs
    from tests.megaflow.compiler import compile_invocations

    specs = [
        CapabilityDefinition(
            name=name, title=name, description=name, input_schema=SandboxCodegenCapabilityArgs.model_json_schema(),
        )
        for name in ("sandbox.codegen", "tools.sandbox_codegen")
    ]
    inventory = compile_invocations(specs, manifest_url="https://sandbox.test/manifest")
    assert inventory.covered_count == 2
    for call in inventory.invocations:
        args = SandboxCodegenCapabilityArgs.model_validate(call.args)
        assert args.code and not args.task and not args.uses


def test_global_search_requires_its_own_namespace() -> None:
    from core.capabilities import CapabilityDefinition
    from core.clients.rag_models import RagCreateNamespaceArgs, RagGlobalSearchArgs, RagSearchArgs
    from tests.megaflow.compiler import compile_invocations

    search = CapabilityDefinition(
        name="rag.global_search", title="Search", description="Search", input_schema=RagGlobalSearchArgs.model_json_schema(),
    )
    create = CapabilityDefinition(
        name="rag.create_namespace", title="Create", description="Create", input_schema=RagCreateNamespaceArgs.model_json_schema(),
    )
    url = "https://sandbox.test/manifest"
    missing = compile_invocations([search], manifest_url=url)
    assert not missing.invocations
    assert "namespace_ids" in missing.uncovered[search.name]
    selected = CapabilityDefinition(
        name="rag.search", title="Search collection", description="Search", input_schema=RagSearchArgs.model_json_schema(),
    )
    inventory = compile_invocations([search, selected, create], manifest_url=url)
    first, second, third = order_invocations(inventory.invocations)
    assert first.capability == create.name
    assert third.args["collection_id"] == ("state_field", "context_id")
    assert second.args["namespace_ids"] == [("state_ref", create.name, "namespace_id")]
    graph = build_coverage_graph([first, second], language="python")
    assert "'namespace_ids': [state.get('res_namespace_id')]" in graph["nodes"]["cov_0"]["code"]


def test_rag_status_depends_on_indexing_and_content_on_ingestion() -> None:
    from core.capabilities import CapabilityDefinition
    from tests.megaflow.compiler import compile_invocations

    fields = {
        "rag.get_document_processing_status": ["namespace_id", "document_id"],
        "rag.get_namespace_document_content": ["namespace_id", "document_id"],
        "rag.index_file": ["namespace_id", "file_id"],
        "rag.ingest_text": ["namespace_id", "collection_id", "text"],
        "rag.create_namespace": ["name"],
        "files.create": ["original_name"],
        "documents.create_empty": ["title"],
    }
    specs = [
        CapabilityDefinition(
            name=name, title=name, description=name,
            input_schema={"required": keys, "properties": {key: {} for key in keys}},
        )
        for name, keys in fields.items()
    ]
    inventory = compile_invocations(specs, manifest_url="https://sandbox.test/manifest")
    assert not inventory.uncovered
    calls = {item.capability: item.args for item in order_invocations(inventory.invocations)}
    assert calls["rag.get_document_processing_status"]["document_id"] == ("state_ref", "rag.index_file", "rag_file_id")
    assert calls["rag.get_namespace_document_content"]["document_id"] == ("state_ref", "rag.ingest_text", "rag_text_id")


def test_mock_responses_follow_calls_and_concurrent_sessions() -> None:
    from tests.megaflow.compiler import mock_response_count

    calls = [
        Invocation(name, {}) for name in (
            "images.generate", "images.edit", "tools.images_generate", "tools.images_edit",
            "text.format_markdown", "text.summarize", "tools.format_text_markdown", "tools.summarize_text",
            "llm.complete", "llm.complete", "log.info", "sandbox.codegen",
        )
    ]
    assert mock_response_count(calls, 1) == 10
    assert mock_response_count(calls, 50) == 500


def test_assistant_trial_uses_its_own_published_revision_in_every_language() -> None:
    from core.capabilities import CapabilityDefinition
    from tests.megaflow.compiler import COVERAGE_CODEGEN, compile_invocations

    names = ["tools.flows_create_assistant", "tools.flows_revise_assistant", "tools.flows_run_assistant"]
    specs = [
        CapabilityDefinition(name=name, title=name, description=name, input_schema={
            "properties": {"name": {}, "instructions": {}, "flow_id": {}, "version": {}},
        })
        for name in reversed(names)
    ]
    inventory = compile_invocations(specs, manifest_url="https://sandbox.test/manifest")
    ordered = order_invocations(inventory.invocations)
    assert [item.capability for item in ordered] == names
    create, revise, trial = ordered
    assert revise.args["flow_id"] == trial.args["flow_id"] == ("state_ref", create.capability, "assistant_id")
    assert revise.args["version"] == ("state_ref", create.capability, "assistant_version")
    assert trial.args["version"] == ("state_ref", revise.capability, "revised_version")
    for language in COVERAGE_CODEGEN:
        code = build_coverage_graph(ordered, language=language)["nodes"]["cov_0"]["code"]
        # A C# lookup checks ContainsKey before reading the same key.
        # Check each write and its consumer, independent of lookup syntax.
        for key, consumer in (("res_assistant_version", revise), ("res_revised_version", trial)):
            write, read = [line for line in code.splitlines() if key in line]
            assert "deepfind" in write.lower().replace("_", ""), language
            assert consumer.capability in read, language


def test_plan_read_waits_for_the_session_write() -> None:
    read = Invocation("tools.agent_plan_get", {})
    write = Invocation("tools.agent_plan_write", {})
    assert order_invocations([read, write]) == [write, read]
    with pytest.raises(ValueError, match="tools.agent_plan_write|tools.agent_plan_get"):
        _ = order_invocations([read])
