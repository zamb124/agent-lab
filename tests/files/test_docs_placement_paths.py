"""Пути источников в дереве Документов любой глубины."""

from __future__ import annotations

import pytest

from core.documents.paths import source_catalog_path
from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
from core.files.registry import (
    DOCS_PLACEMENT_EXEMPT_SOURCE_KINDS,
    PLACED_SOURCE_KINDS,
    is_docs_placement_exempt,
)
from core.files.storage import stored_file_name


def test_every_source_kind_is_placed_or_exempt() -> None:
    for kind in FileSourceKind:
        assert (kind in DOCS_PLACEMENT_EXEMPT_SOURCE_KINDS) != (kind in PLACED_SOURCE_KINDS)
        assert is_docs_placement_exempt(kind) is (kind in DOCS_PLACEMENT_EXEMPT_SOURCE_KINDS)


@pytest.mark.parametrize(
    ("kind", "source_ref", "expected"),
    [
        (
            FileSourceKind.MAIL_MESSAGE,
            FileSourceRef(mailbox_email="user@example.com", mail_subject="Hello World", mail_uid="42"),
            ["Mail", "user@example.com", "hello-world"],
        ),
        (
            FileSourceKind.MAIL_MESSAGE,
            FileSourceRef(mailbox_email="user@example.com", mail_uid="99"),
            ["Mail", "user@example.com", "99"],
        ),
        (
            FileSourceKind.SYNC_MESSAGE,
            FileSourceRef(channel_id="ch1"),
            ["Sync", "ch1"],
        ),
        (
            FileSourceKind.SYNC_CHANNEL_ASSET,
            FileSourceRef(channel_id="ch1"),
            ["Sync", "ch1", "assets"],
        ),
        (
            FileSourceKind.SYNC_CALL_RECORDING,
            FileSourceRef(channel_id="ch1", call_id="call1"),
            ["Sync", "ch1", "calls", "call1"],
        ),
        (
            FileSourceKind.SYNC_SPEECH_SEGMENT,
            FileSourceRef(channel_id="ch1", call_id="call1"),
            ["Sync", "ch1", "calls", "call1", "speech"],
        ),
        (
            FileSourceKind.FLOW_SESSION,
            FileSourceRef(flow_id="my_flow", session_id="sess1"),
            ["Flows", "my-flow", "sess1"],
        ),
        (
            FileSourceKind.FLOW_ASSET,
            FileSourceRef(flow_id="my_flow"),
            ["Flows", "my-flow"],
        ),
        (
            FileSourceKind.NETWORKLE_ENTITY,
            FileSourceRef(entity_type="person", entity_id="e1", entity_title="Ada Lovelace"),
            ["Networkle", "person", "ada-lovelace"],
        ),
        (
            FileSourceKind.WORK_ITEM,
            FileSourceRef(work_item_id="wi1"),
            ["Worktracker", "queues", "boards", "wi1"],
        ),
        (
            FileSourceKind.WORK_ITEM,
            FileSourceRef(work_item_id="wi1", work_queue_id="q1", board_id="b1"),
            ["Worktracker", "q1", "b1", "wi1"],
        ),
        (
            FileSourceKind.CALENDAR_EVENT,
            FileSourceRef(event_id="ev1"),
            ["Calendar", "ev1"],
        ),
        (
            FileSourceKind.BROWSER_ARTIFACT,
            FileSourceRef(browser_session_id="bs1"),
            ["Browser", "bs1"],
        ),
        (
            FileSourceKind.RAG_DOCUMENT,
            FileSourceRef(namespace_id="ns1"),
            ["RAG", "ns1"],
        ),
        (
            FileSourceKind.WIKI_PAGE,
            FileSourceRef(namespace_id="knowledge", wiki_page_id="page-1"),
            ["Wiki", "knowledge", "page-1"],
        ),
        (
            FileSourceKind.PRODUCT,
            FileSourceRef(shop_id="shop_1"),
            ["Shop", "shop_1"],
        ),
        (
            FileSourceKind.PRODUCT,
            FileSourceRef(shop_id="shop_1", product_id="prd_1"),
            ["Products", "prd_1"],
        ),
        (
            FileSourceKind.CODE_AGENT_SOURCE,
            FileSourceRef(flow_id="my_flow", branch_id="default", node_id="n1"),
            ["Flows", "my-flow", "code_agent", "n1"],
        ),
        (
            FileSourceKind.CODE_AGENT_SOURCE,
            FileSourceRef(flow_id="my_flow", branch_id="default", node_id="n1", relative_dir="src/lib"),
            ["Flows", "my-flow", "code_agent", "n1", "src", "lib"],
        ),
        (
            FileSourceKind.CODE_AGENT_SOURCE,
            FileSourceRef(flow_id="my_flow", branch_id="review", node_id="n1", relative_dir="src/lib"),
            ["Flows", "my-flow", "branches", "review", "code_agent", "n1", "src", "lib"],
        ),
    ],
)
def test_source_catalog_path(kind: FileSourceKind, source_ref: FileSourceRef, expected: list[str]) -> None:
    assert source_catalog_path(kind, source_ref) == expected


@pytest.mark.parametrize("kind", [FileSourceKind.SYNC_CALL_RECORDING, FileSourceKind.SYNC_SPEECH_SEGMENT])
def test_recording_requires_both_channel_and_call(kind: FileSourceKind) -> None:
    with pytest.raises(ValueError, match="call_id required"):
        _ = FileCreateSpec.model_validate({
            "source_kind": kind, "source_ref": {"channel_id": "chat"}, "retention": {"kind": "platform_default"},
        })


def test_channel_cannot_be_used_as_parent_for_an_unrelated_source() -> None:
    with pytest.raises(ValueError, match="reserved for Sync"):
        _ = FileCreateSpec.model_validate({
            "source_kind": "platform_auxiliary", "source_ref": {"channel_id": "chat"},
            "retention": {"kind": "platform_default"},
        })


@pytest.mark.parametrize("kind", ["sync_message", "sync_channel_asset", "sync_call_recording", "sync_speech_segment"])
@pytest.mark.parametrize("extra", [
    {"placement": {"catalog_path": ["Company"]}},
    {"post_create": {"is_public": True}},
    {"post_create": {"rag_index_namespace": "knowledge"}},
    {"post_create": {"rag_metadata": {"visibility": "public"}}},
])
def test_sync_file_has_one_access_boundary(kind: str, extra: dict[str, object]) -> None:
    ref = {"channel_id": "channel"}
    if kind in {"sync_call_recording", "sync_speech_segment"}:
        ref["call_id"] = "call"
    source = {"source_kind": kind, "source_ref": ref, "retention": {"kind": "platform_default"}}
    private = FileCreateSpec.model_validate({**source, "post_create": {"is_public": False}})
    assert private.source_ref.channel_id == ref["channel_id"]
    with pytest.raises(ValueError, match="inherit placement and access"):
        _ = FileCreateSpec.model_validate({**source, **extra})


def test_code_agent_source_requires_explicit_branch() -> None:
    with pytest.raises(ValueError, match="branch_id required"):
        source_catalog_path(FileSourceKind.CODE_AGENT_SOURCE, FileSourceRef(flow_id="my_flow", node_id="n1"))


@pytest.mark.parametrize(("kind", "field"), [
    ("networkle_entity", "entity_id"),
    ("stock_entity", "entity_id"),
    ("office_document", "placement"),
    ("sync_message", "channel_id"),
    ("sync_channel_asset", "channel_id"),
    ("sync_call_recording", "channel_id"),
    ("sync_speech_segment", "channel_id"),
])
def test_file_placement_is_checked_after_deserialization(kind: str, field: str) -> None:
    with pytest.raises(ValueError, match=field):
        _ = FileCreateSpec.model_validate({
            "source_kind": kind, "source_ref": {}, "retention": {"kind": "platform_default"},
        })


@pytest.mark.parametrize("filename", ["Gemfile", "Makefile", ".env", "main.rb"])
def test_source_name_survives_upload(filename: str) -> None:
    spec = FileCreateSpec.model_validate({
        "source_kind": "code_agent_source",
        "source_ref": {"flow_id": "flow", "node_id": "report", "branch_id": "main"},
        "retention": {"kind": "platform_default"},
    })
    assert stored_file_name(
        filename, "application/octet-stream", source_kind=spec.source_kind, keep_exact_name=spec.keep_exact_name
    ) == filename


def test_extension_inference_for_regular_files() -> None:
    kind = FileSourceKind.PLATFORM_AUXILIARY
    assert stored_file_name("report", "text/plain", source_kind=kind, keep_exact_name=False) == "report.txt"
    assert stored_file_name("report", "text/plain", source_kind=kind, keep_exact_name=True) == "report"
