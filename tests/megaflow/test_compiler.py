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
