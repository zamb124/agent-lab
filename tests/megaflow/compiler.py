"""Schema-driven coverage compiler для mega-flow.

Ядро: resource dependency graph. Producer-capabilities создают ресурсы
(file_id, wiki_page_id, channel_id...) и складывают результат в state;
consumer-capabilities получают ссылки через state-lookup expressions.
Остальные аргументы синтезируются из JSON Schema (тип/enum/default/format).

Fail-closed: capability без покрытия попадает в inventory как uncovered
с причиной — silent skip запрещён.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from core.capabilities import CapabilityDefinition
from core.clients.networkle_models import NetworkleMemoryImportArgs
from tests.megaflow.matrix import GATEWAY_MANIFEST_PATH


@dataclass
class Invocation:
    """Один вызов capability в mega-graph."""

    capability: str
    # literal — python literal; ("state_ref", producer_key, path) — runtime lookup
    args: dict[str, Any]
    produces: str | None = None  # ключ state для результата
    destructive: bool = False


@dataclass
class CoverageInventory:
    invocations: list[Invocation]
    uncovered: dict[str, str]  # capability -> причина
    total: int

    @property
    def covered_count(self) -> int:
        return len({i.capability for i in self.invocations})


# Синтез значений из JSON Schema
# ---------------------------------------------------------------------------

# field-name overrides: точные значения для специальных полей
FIELD_LITERALS: dict[str, Any] = {
    "language": "python",
    "method": "GET",
    "level": "info",
    "column_type": "text",
    "content": "megaflow content",
    "message": "megaflow message",
    "text": "megaflow text",
    "question": "megaflow question",
    "title": "megaflow title",
    "name": "megaflow name",
    "body": "megaflow body",
    "body_markdown": "megaflow markdown",
    "description": "megaflow description",
    "prompt": "megaflow prompt",
    "sql": "SELECT 1",
    "expression": "2+2",
    "event_type": "megaflow.trace",
    "slug": "megaflow-slug",
    "resolution_text": "megaflow resolution",
    "comment": "megaflow comment",
    "task": "return 1+1",
    "wall_time_limit_seconds": 30,
    "relationship_type": "related_to",
    "date": "2030-01-15",
    "date_from": "2030-01-15",
    "date_to": "2030-01-16",
    "original_name": "megaflow.txt",
    "path": "/megaflow",
}


def synthesize_value(field_name: str, prop: dict[str, Any]) -> Any:
    """Синтезирует значение по schema property. Не ресурсные ссылки."""
    if field_name in FIELD_LITERALS:
        return FIELD_LITERALS[field_name]
    if "enum" in prop and prop["enum"]:
        return prop["enum"][0]
    if "const" in prop:
        return prop["const"]
    if "default" in prop:
        return prop["default"]
    t = prop.get("type")
    if t == "string":
        return f"megaflow {field_name}"
    if t == "integer":
        return 1
    if t == "number":
        return 1.0
    if t == "boolean":
        return True
    if t == "array":
        item_schema = prop.get("items") or {}
        return [synthesize_value(field_name, item_schema)] if item_schema else []
    if t == "object":
        req = (prop.get("required") or []) if isinstance(prop.get("properties"), dict) else []
        if req:
            return {k: synthesize_value(k, prop["properties"].get(k) or {}) for k in req}
        return {}
    if isinstance(t, list):  # nullable unions
        for variant in t:
            if variant != "null":
                return synthesize_value(field_name, {**prop, "type": variant})
        return None
    return f"megaflow {field_name}"


# ---------------------------------------------------------------------------
# Resource model: producers и extraction paths
# ---------------------------------------------------------------------------

# resource field → producer capability. Extraction — runtime deep_find по
# candidate keys (resource name, без префиксов, "id") — устойчиво к shape результатов.
RESOURCE_PRODUCERS: dict[str, str] = {
    "file_id": "files.create",
    "image_id": "images.generate",
    "wiki_page_id": "wiki.create_page",
    "wiki_comment_id": "wiki.create_comment",
    "channel_id": "sync.create_channel",
    # root_message_id also resolves via the _message_id suffix. Store the
    # producer's actual result once for both thread and message operations.
    "message_id": "sync.send_message",
    "thread_id": "sync.create_thread",
    "catalog_id": "documents.create_catalog",
    "note_id": "networkle.create_note",
    "entity_id": "networkle.create_entity",
    "work_queue_id": "worktracker.create_queue",
    "board_id": "worktracker.create_board",
    "namespace_id": "rag.create_namespace",
    "rag_file_id": "rag.index_file",
    "rag_text_id": "rag.ingest_text",
    "work_item_id": "worktracker.create_manual_task",
    "assistant_id": "tools.flows_create_assistant",
    "revised_version": "tools.flows_revise_assistant",
    "spreadsheet_id": "tools.sheets_create_spreadsheet",
    "document_id": "documents.create_empty",
    "relationship_id": "networkle.create_relationship",
    "table_file_id": "tables.create",
    "tool_table_file_id": "tools.tables_create",
    "row_id": "tables.insert",
    "tool_row_id": "tools.tables_insert",
    "mailbox_binding_id": "tools.mail_create_mailbox",
}

# producer → дополнительные ресурсы, извлекаемые из того же результата
PRODUCER_EXTRA_RESOURCES: dict[str, list[str]] = {
    "tools.flows_create_assistant": ["assistant_version"],
    "tools.sheets_create_spreadsheet": ["sheet_id"],
    "wiki.create_page": ["wiki_revision_id"],
}

# producer-specific аргументы (required fields producers, не ресурсные ссылки)
PRODUCER_ARGS: dict[str, dict[str, object]] = {
    "networkle.create_entity": {"entity_type": "contact", "name": "megaflow entity"},
    "networkle.create_note": {"name": "megaflow note", "description": "megaflow note body"},
    "worktracker.create_queue": {"name": "megaflow queue"},
    "worktracker.create_board": {"name": "megaflow board"},
    "wiki.create_comment": {"body_markdown": "megaflow comment"},
    "rag.create_namespace": {"name": ("state_field", "context_id")},
    "documents.create_catalog": {"title": ("state_field", "context_id")},
    "worktracker.create_manual_task": {"title": "megaflow task"},
    "documents.create_empty": {"title": "megaflow doc"},
}

# capability-level literal overrides для enum-like специальных полей
CAPABILITY_FIELD_LITERALS: dict[str, dict[str, object]] = {
    "documents.get_access": {"resource_kind": "catalog"},
    "documents.patch_access": {"resource_kind": "catalog"},
    "documents.rotate_public_link": {"resource_kind": "catalog"},
    "wiki.list_backlinks": {"target_kind": "wiki_page"},
    "tools.wiki_list_backlinks": {"target_kind": "wiki_page"},
}

# capability → per-field overrides: literal или ("state_ref", producer_cap, path)
ARG_OVERRIDES: dict[str, dict[str, Any]] = {
    "rag.search": {"collection_id": ("state_field", "context_id")},
    "sandbox.codegen": {"code": "async def run(args, state):\n    return 1 + 1"},
    "calendar.list": {"start_at": "2030-01-15T10:00:00Z", "end_at": "2030-01-15T11:00:00Z"},
    "rag.get_document_processing_status": {"document_id": ("state_ref", "rag.index_file", "rag_file_id")},
    "rag.get_documents_processing_statuses": {"document_ids": [("state_ref", "rag.index_file", "rag_file_id")]},
    "rag.get_namespace_document_content": {"document_id": ("state_ref", "rag.ingest_text", "rag_text_id")},
    "rag.delete_document_index": {"document_id": ("state_ref", "rag.index_file", "rag_file_id")},
    "rag.delete_namespace_document": {"document_id": ("state_ref", "rag.ingest_text", "rag_text_id")},
    "platform.request": {"service": "sandbox", "method": "GET", "path": GATEWAY_MANIFEST_PATH},
    "channel.send_with_buttons": {"buttons": ["Продолжить"]},
    "documents.patch_access": {"link_enabled": True, "link_permission": "viewer"},
    "documents.update_catalog": {"company_visible": False},
    "files.create": {"content": "megaflow file body", "original_name": "megaflow-shared.txt"},
    "images.edit": {"references": [{"file_id": ("state_ref", "images.generate", "image_id")}]},
    "files.compare": {
        "left": {"file_id": ("state_ref", "files.create", "file_id")},
        "right": {"file_id": ("state_ref", "files.create", "file_id")},
    },
    "files.edit": {"search_text": "megaflow file body", "replacement_text": "updated megaflow body"},
    "files.fill_docx_template": {
        "file_id": ("state_ref", "documents.create_empty", "document_id"),
        "output_original_name": "megaflow-filled.docx",
    },
    "files.grep": {"refs": [{"file_id": ("state_ref", "files.create", "file_id")}], "pattern": "megaflow"},
    "files.read": {"file_ids": [("state_ref", "files.create", "file_id")]},
    "files.locate_image_regions": {"sections": [{"title": "menu", "items": [{"name": "coffee"}]}]},
    "files.materialize_image_regions": {"sections": [{"title": "menu", "items": [{"name": "coffee"}]}]},
    "wiki.create_page": {"title": "megaflow page", "body_markdown": "megaflow body"},
    "worktracker.create": {"title": "megaflow work item"},
    "sync.create_channel": {"type": "topic", "is_private": True, "name": ("state_field", "context_id")},
    "sync.update_channel": {"is_private": True},
    "networkle.merge_entities": {
        "source_entity_id": ("state_ref", "merge_source", "merge_source"),
        "scalar_choices": {"name": "survivor"},
    },
    "networkle.update_entity": {"name": ("state_field", "context_id")},
    "tools.flows_create_assistant": {"name": ("state_field", "context_id")},
    "tools.flows_revise_assistant": {"instructions": "Summarize the supplied MegaFlow test message."},
    "tools.schedule_one_time_task": {"run_at": "2030-01-15T10:00:00Z"},
    "tools.create_viz": {"kind": "flowchart", "source": "flowchart LR\nA-->B"},
    "tools.gdocs_delete_range": {"start_index": 1, "end_index": 2},
    "tools.sheets_batch_update_values": {"data": [{"range": "A1", "values": [["MegaFlow"]]}]},
    "tools.sheets_batch_get_values": {"ranges": ["A1"]},
    "tools.sheets_batch_clear_values": {"ranges": ["A1"]},
    "tools.agent_plan_write": {"steps": [{"id": "step1", "title": "MegaFlow", "status": "in_progress"}]},
    "worktracker.reassign": {"assignment": {"assignee_kind": "unassigned"}},
    "worktracker.add_queue_member": {"member": {"actor_kind": "user", "user_id": ("state_field", "user_id")}},
    "worktracker.remove_queue_member": {"member": {"actor_kind": "user", "user_id": ("state_field", "user_id")}},
    "documents.update_cells": {"cells": {"A1": "MegaFlow"}},
    "tools.documents_update_cells": {"cells": {"A1": "MegaFlow"}},
}

ARG_OVERRIDES["tools.calendar_list"] = ARG_OVERRIDES["calendar.list"]
ARG_OVERRIDES["tools.compare_files"] = ARG_OVERRIDES["files.compare"]
ARG_OVERRIDES["tools.images_edit"] = ARG_OVERRIDES["images.edit"]
ARG_OVERRIDES["tools.sandbox_codegen"] = ARG_OVERRIDES["sandbox.codegen"]
ARG_OVERRIDES["tools.rag_search"] = ARG_OVERRIDES["rag.search"]
ARG_OVERRIDES["tools.sync_create_channel"] = ARG_OVERRIDES["sync.create_channel"]
ARG_OVERRIDES["tools.sync_update_channel"] = ARG_OVERRIDES["sync.update_channel"]

_COLUMNS = [{"name": "label", "column_type": "text"}]
ARG_OVERRIDES["tables.create"] = {
    "original_name": "megaflow.sqlite", "scope": "flow_session",
    "flow_id": ("state_field", "flow_id"), "session_id": ("state_field", "session_id"),
    "tables": [{"name": "data", "columns": _COLUMNS}],
}
ARG_OVERRIDES["tables.create_table"] = {"name": "extra", "columns": _COLUMNS}
ARG_OVERRIDES["tables.add_column"] = {"name": "notes"}
ARG_OVERRIDES["tools.tables_create"] = {"name": "megaflow-tools", "columns": _COLUMNS}


def _table_args(name: str) -> dict[str, Any]:
    # Native capabilities and tools each have their own session file and row.
    prefix = "tools.tables_" if name.startswith("tools.") else "tables."
    kind = "tool_" if name.startswith("tools.") else ""
    row = ("state_ref", prefix + "insert", kind + "row_id")
    return {
        "file_id": ("state_ref", prefix + "create", kind + "table_file_id"),
        "table_name": "data", "rows": [{"label": "initial"}],
        "values": {"label": "updated"}, "row_id": row, "row_ids": [row],
        "sql": "SELECT label FROM data",
    }


DESTRUCTIVE_VERBS = ("delete", "cancel", "close", "remove", "archive", "complete")

CONTROL_CAPABILITIES = {
    "flow.ask_user",
    "tools.hitl_operator_task",
}

# One short input per invocation. Both the direct capabilities and their
# tool adapters can appear in the same graph.
_MOCK_LLM_CALLS = frozenset({
    "images.generate", "images.edit", "tools.images_generate", "tools.images_edit",
    "text.format_markdown", "text.summarize", "tools.format_text_markdown", "tools.summarize_text",
    "networkle.create_note_and_analyze", "tools.networkle_create_note_and_analyze",
    "networkle.analyze_note_text", "tools.networkle_analyze_note_text",
    "llm.complete", "tools.flows_run_assistant",
})


def mock_response_count(invocations: list[Invocation], size: int) -> int:
    return size * sum(call.capability in _MOCK_LLM_CALLS for call in invocations)


def is_destructive(capability: str) -> bool:
    tail = capability.split(".")[-1]
    return any(tail.startswith(v) or f"_{v}" in tail for v in DESTRUCTIVE_VERBS)


# ---------------------------------------------------------------------------
# Компилятор
# ---------------------------------------------------------------------------


def compile_invocations(
    specs: list[CapabilityDefinition], *, manifest_url: str, memory: NetworkleMemoryImportArgs | None = None,
) -> CoverageInventory:
    """Строит invocation list с resource wiring из manifest specs."""
    uncovered: dict[str, str] = {}
    invocations: list[Invocation] = []
    spec_by_name = {s.name: s for s in specs}
    available_producers = {
        resource: producer
        for resource, producer in RESOURCE_PRODUCERS.items()
        if producer in spec_by_name
    }
    for producer, extras in PRODUCER_EXTRA_RESOURCES.items():
        if producer in spec_by_name:
            for extra in extras:
                available_producers.setdefault(extra, producer)

    for spec in specs:
        if spec.name in CONTROL_CAPABILITIES:
            uncovered[spec.name] = "control-plane: dedicated topology node"
            continue
        schema = spec.input_schema
        props = schema.get("properties", {})
        required = schema.get("required", [])
        if not isinstance(props, dict) or not isinstance(required, list):
            raise ValueError(f"{spec.name}: invalid object schema")
        # A patch can require at least one optional change even though the
        # JSON schema lists only the target ID as mandatory.
        args = {k: v for k, v in ARG_OVERRIDES.get(spec.name, {}).items() if k in props}
        if spec.name in {"tools.flows_revise_assistant", "tools.flows_run_assistant"}:
            create = "tools.flows_create_assistant"
            revise = "tools.flows_revise_assistant"
            if create not in spec_by_name:
                uncovered[spec.name] = "missing assistant producer"
                continue
            args["flow_id"] = ("state_ref", create, "assistant_id")
            args["version"] = ("state_ref", create, "assistant_version")
            if spec.name == "tools.flows_run_assistant" and revise in spec_by_name:
                args["version"] = ("state_ref", revise, "revised_version")
        if spec.name.startswith("tools.sheets_") and "range" in required:
            args["range"] = "A1"
        if spec.name.startswith(("tables.", "tools.tables_")) and "file_id" in props:
            args.update({k: v for k, v in _table_args(spec.name).items() if k in required})
        if spec.name in {"sync.create_channel", "tools.sync_create_channel"}:
            if memory is None:
                raise ValueError(f"{spec.name} requires a test namespace")
            args["namespace"] = memory.namespace
        if spec.name in {"networkle.import_memory", "tools.networkle_memory_import"}:
            if memory is None:
                raise ValueError(f"{spec.name} requires a versioned source and a private memory bank")
            args.update(memory.model_dump(mode="json", exclude_none=True))
        if memory is not None and spec.name.startswith(("networkle.memory_", "tools.networkle_memory_")):
            if "namespace" in required:
                args["namespace"] = memory.namespace
            if "idempotency_key" in required:
                args["idempotency_key"] = ("state_field", "context_id")
        missing = ""
        for fname in required:
            if not isinstance(fname, str):
                raise ValueError(f"{spec.name}: expected a property name")
            if fname in args:
                continue
            if fname == "url":
                args[fname] = manifest_url
                continue
            if spec.name == "rag.global_search" and fname == "namespace_ids":
                # The array must refer to the current session's namespace, just
                # like the singular namespace_id on the other RAG operations.
                if "namespace_id" not in available_producers:
                    missing = fname
                    break
                args[fname] = [("state_ref", available_producers["namespace_id"], "namespace_id")]
                continue
            producer_override = (PRODUCER_ARGS.get(spec.name) or {}).get(fname)
            if producer_override is not None:
                args[fname] = producer_override
                continue
            cap_literal = (CAPABILITY_FIELD_LITERALS.get(spec.name) or {}).get(fname)
            if cap_literal is not None:
                args[fname] = cap_literal
                continue
            if fname == "collection_id" and "namespace_id" in props:
                args[fname] = ("state_field", "context_id")
                continue
            if fname == "resource_id" and "documents" in spec.name:
                if "documents.create_catalog" in spec_by_name:
                    args[fname] = ("state_ref", "documents.create_catalog", "catalog_id")
                    continue
            if fname in ("user_id", "assignee_user_id"):
                args[fname] = ("state_field", "user_id")
                continue
            if fname == "flow_id" and spec.name.startswith(("tools.flows_", "flows.")):
                args[fname] = ("state_field", "flow_id")
                continue
            if fname == "target_id" and "backlinks" in spec.name:
                if "wiki.create_page" in spec_by_name:
                    args[fname] = ("state_ref", "wiki.create_page", "wiki_page_id")
                    continue
            # exact match ресурса или суффиксный (_<resource>), но не self-produce
            wired = False
            for resource, producer in available_producers.items():
                if fname == resource or fname.endswith("_" + resource):
                    if producer == spec.name:
                        continue
                    args[fname] = ("state_ref", producer, resource)
                    wired = True
                    break
            if wired:
                continue
            if fname.endswith("_id") or fname == "id":
                missing = fname
                break
            prop = props.get(fname, {})
            if not isinstance(prop, dict):
                raise ValueError(f"{spec.name}: invalid property {fname}")
            args[fname] = synthesize_value(fname, prop)
        if missing:
            uncovered[spec.name] = f"unresolvable resource reference in required args: {missing}"
            continue
        is_producer = spec.name in available_producers.values()
        invocations.append(
            Invocation(
                capability=spec.name,
                args=args,
                produces=spec.name if is_producer else None,
                destructive=is_destructive(spec.name),
            )
        )
        # A merge consumes a second contact. Create it inside the session so
        # concurrent sessions never delete each other's source.
        if spec.name == "networkle.create_entity" and "networkle.merge_entities" in spec_by_name:
            invocations.append(Invocation(
                spec.name, {**args, "name": ("state_field", "context_id")}, produces="merge_source",
            ))
    return CoverageInventory(invocations=invocations, uncovered=uncovered, total=len(specs))


def _dependencies(value: Any) -> Iterator[str]:
    if isinstance(value, tuple) and value and value[0] == "state_ref":
        yield value[1]
    elif isinstance(value, dict):
        for item in value.values():
            yield from _dependencies(item)
    elif isinstance(value, list):
        for item in value:
            yield from _dependencies(item)


def order_invocations(invocations: list[Invocation]) -> list[Invocation]:
    """Топологический порядок: producer перед consumers по state_ref-зависимостям,
    destructive в хвосте."""
    ordered: list[Invocation] = []
    emitted: set[str] = set()
    for destructive in (False, True):
        pending = [inv for inv in invocations if inv.destructive == destructive]
        # Keep the checklist operations together in the same code node.
        pending.sort(key=lambda call: {"tools.agent_plan_write": 0, "tools.agent_plan_get": 1}.get(call.capability, 2))
        while pending:
            deferred = []
            for inv in pending:
                dependencies = set(_dependencies(inv.args))
                # The plan is read from the session state, not from an argument.
                if inv.capability == "tools.agent_plan_get":
                    dependencies.add("tools.agent_plan_write")
                if dependencies <= emitted:
                    ordered.append(inv)
                    emitted.add(inv.produces or inv.capability)
                else:
                    deferred.append(inv)
            if len(deferred) == len(pending):
                raise ValueError(f"Unresolved invocation dependencies: {[inv.capability for inv in pending]}")
            pending = deferred
    return ordered


# ---------------------------------------------------------------------------
# Python codegen
# ---------------------------------------------------------------------------


def _resource_for_producer(producer: str) -> str:
    if producer == "merge_source":
        return producer
    for resource, prod in RESOURCE_PRODUCERS.items():
        if prod == producer:
            return resource
    raise KeyError(producer)


def _produced_resources(producer: str | None) -> tuple[str, ...]:
    if producer is None:
        return ()
    return (_resource_for_producer(producer), *PRODUCER_EXTRA_RESOURCES.get(producer, ()))


def _candidate_keys(resource: str) -> tuple[str, ...]:
    if resource == "assistant_id":
        return ("flow_id",)
    if resource in ("assistant_version", "revised_version"):
        return ("version",)
    if resource in ("table_file_id", "tool_table_file_id"):
        return ("file_id",)
    if resource in ("row_id", "tool_row_id"):
        return ("row_ids",)
    if resource == "namespace_id":
        return ("name", "namespace_id")
    if resource in ("rag_file_id", "rag_text_id"):
        return ("document_id",)
    if resource == "merge_source":
        return ("entity_id", "id")
    if resource == "note_id":
        return ("entity_id", "note_id", "id")
    if resource in ("document_id", "image_id"):
        return ("file_id", resource, "id")
    stripped = resource
    for prefix in ("wiki_", "work_", "root_"):
        if stripped.startswith(prefix):
            stripped = stripped[len(prefix):]
            break
    return (resource, stripped, "id")


def _candidate_keys_repr(resource: str) -> str:
    return ", ".join(repr(k) for k in _candidate_keys(resource))


def _py_expr(value: Any) -> str:
    if isinstance(value, dict):
        return "{" + ", ".join(f"{key!r}: {_py_expr(item)}" for key, item in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(_py_expr(item) for item in value) + "]"
    if isinstance(value, tuple) and value and value[0] == "state_field":
        return f"(state.get({value[1]!r}) or '')"
    if isinstance(value, tuple) and value and value[0] == "state_ref":
        _, producer, resource = value
        key = f"res_{resource}"
        return f"state.get({key!r})"
    return repr(value)


def python_coverage_node_code(invocations: list[Invocation], *, tag: str) -> str:
    """Generic-call форма: capability(name, **kwargs) — uniform семантика всех языков."""
    lines = [
        "async def run(args, state):",
        "    def _deep_find(obj, keys):",
        "        if isinstance(obj, dict):",
        "            for k in keys:",
        "                if k in obj and obj[k] is not None:",
        "                    return obj[k]",
        "            for v in obj.values():",
        "                found = _deep_find(v, keys)",
        "                if found is not None:",
        "                    return found",
        "        elif isinstance(obj, (list, tuple)):",
        "            for item in obj:",
        "                found = _deep_find(item, keys)",
        "                if found is not None:",
        "                    return found",
        "        return None",
        "    records = {}",
    ]
    for idx, inv in enumerate(invocations):
        key = f"{tag}_{idx}"
        kwargs_items = ", ".join(f"{k!r}: {_py_expr(v)}" for k, v in inv.args.items())
        call = f"capability({inv.capability!r}, **{{{kwargs_items}}})"
        lines.append("    try:")
        lines.append(f"        _r = await {call}")
        for resource in _produced_resources(inv.produces):
            value = f"_deep_find(_r, ({_candidate_keys_repr(resource)},))"
            if resource in ("row_id", "tool_row_id"):
                value += "[0]"
            lines.append(f"        state['res_{resource}'] = {value}")
        lines.append(f"        records[{key!r}] = {{'ok': True, 'capability': {inv.capability!r}, 'result_type': type(_r).__name__}}")
        lines.append("    except Exception as _e:")
        lines.append(f"        records[{key!r}] = {{'ok': False, 'capability': {inv.capability!r}, 'error': str(_e)[:300]}}")
    lines.append(f"    state['covrec_{tag}'] = records")
    lines.append("    return {'records': records}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Multi-language codegen: JS/TS/Go/C#
# ---------------------------------------------------------------------------


def _js_literal(value: Any) -> str:
    """JS/TS object literal для python-значения."""
    if isinstance(value, tuple) and value and value[0] == "state_field":
        return f'(state[{value[1]!r}] || "")'
    if isinstance(value, tuple) and value and value[0] == "state_ref":
        return f"state['res_{value[2]}']"
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_js_literal(v) for v in value) + "]"
    if isinstance(value, dict):
        items = ", ".join(f"{json.dumps(str(k))}: {_js_literal(v)}" for k, v in value.items())
        return "{" + items + "}"
    return json.dumps(str(value))


def js_coverage_node_code(invocations: list[Invocation], *, tag: str) -> str:
    lines = [
        "async function run(args, state) {",
        "  function _deepFind(obj, keys) {",
        "    if (obj && typeof obj === 'object') {",
        "      if (!Array.isArray(obj)) {",
        "        for (const k of keys) {",
        "          if (obj[k] !== undefined && obj[k] !== null) return obj[k];",
        "        }",
        "      }",
        "      for (const v of Object.values(obj)) {",
        "        const found = _deepFind(v, keys);",
        "        if (found !== undefined && found !== null) return found;",
        "      }",
        "    }",
        "    return undefined;",
        "  }",
        "  const records = {};",
    ]
    for idx, inv in enumerate(invocations):
        key = f"{tag}_{idx}"
        kwargs = ", ".join(f"{json.dumps(k)}: {_js_literal(v)}" for k, v in inv.args.items())
        lines.append("  try {")
        lines.append(f"    const _r{idx} = await capability({json.dumps(inv.capability)}, {{{kwargs}}});")
        for resource in _produced_resources(inv.produces):
            keys = ", ".join(json.dumps(k) for k in _candidate_keys(resource))
            value = f"_deepFind(_r{idx}, [{keys}])"
            if resource in ("row_id", "tool_row_id"):
                value += "[0]"
            lines.append(f"    state['res_{resource}'] = {value};")
        lines.append(f"    records[{json.dumps(key)}] = {{ok: true, capability: {json.dumps(inv.capability)}, result_type: typeof _r{idx}}};")
        lines.append("  } catch (_e) {")
        lines.append(f"    records[{json.dumps(key)}] = {{ok: false, capability: {json.dumps(inv.capability)}, error: String(_e).slice(0, 300)}};")
        lines.append("  }")
    lines.append(f"  state['covrec_{tag}'] = records;")
    lines.append("  return {records};")
    lines.append("}")
    return "\n".join(lines)


def _go_literal(value: Any) -> str:
    if isinstance(value, tuple) and value and value[0] == "state_field":
        return f'func() any {{\n            if v, ok := state[{json.dumps(value[1])}].(string); ok {{\n                return v\n            }}\n            return ""\n        }}()'
    if isinstance(value, tuple) and value and value[0] == "state_ref":
        return f"state[{json.dumps('res_' + value[2])}]"
    if value is None:
        return "nil"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        return "[]any{" + ", ".join(_go_literal(v) for v in value) + "}"
    if isinstance(value, dict):
        items = ", ".join(f"{json.dumps(str(k))}: {_go_literal(v)}" for k, v in value.items())
        return "map[string]any{" + items + "}"
    return json.dumps(str(value))


def go_coverage_node_code(invocations: list[Invocation], *, tag: str) -> str:
    lines = [
        "package main",
        "",
        "func Run(args map[string]any, state map[string]any) (any, error) {",
        "\trecords := map[string]any{}",
    ]
    for idx, inv in enumerate(invocations):
        key = f"{tag}_{idx}"
        kwargs = ", ".join(f"{json.dumps(k)}: {_go_literal(v)}" for k, v in inv.args.items())
        result_var = f"_r{idx}" if inv.produces else "_"
        lines.append(f"\t{result_var}, _err{idx} := Capability({json.dumps(inv.capability)}, map[string]any{{{kwargs}}})")
        lines.append(f"\tif _err{idx} != nil {{")
        lines.append(f"\t\trecords[{json.dumps(key)}] = map[string]any{{\"ok\": false, \"capability\": {json.dumps(inv.capability)}, \"error\": _err{idx}.Error()}}")
        lines.append("\t} else {")
        for resource in _produced_resources(inv.produces):
            keys = ", ".join(json.dumps(k) for k in _candidate_keys(resource))
            value = f"deepFind(_r{idx}, []string{{{keys}}})"
            if resource in ("row_id", "tool_row_id"):
                value += ".([]any)[0]"
            lines.append(f"\t\tstate[{json.dumps('res_' + resource)}] = {value}")
        lines.append(f"\t\trecords[{json.dumps(key)}] = map[string]any{{\"ok\": true, \"capability\": {json.dumps(inv.capability)}}}")
        lines.append("\t}")
    lines.append(f"\tstate[\"covrec_{tag}\"] = records")
    lines.append("\treturn map[string]any{\"records\": records}, nil")
    lines.append("}")
    lines.extend([
        "",
        "func deepFind(obj any, keys []string) any {",
        "\tswitch typed := obj.(type) {",
        "\tcase map[string]any:",
        "\t\tfor _, k := range keys {",
        "\t\t\tif v, ok := typed[k]; ok && v != nil {",
        "\t\t\t\treturn v",
        "\t\t\t}",
        "\t\t}",
        "\t\tfor _, v := range typed {",
        "\t\t\tif found := deepFind(v, keys); found != nil {",
        "\t\t\t\treturn found",
        "\t\t\t}",
        "\t\t}",
        "\tcase []any:",
        "\t\tfor _, item := range typed {",
        "\t\t\tif found := deepFind(item, keys); found != nil {",
        "\t\t\t\treturn found",
        "\t\t\t}",
        "\t\t}",
        "\t}",
        "\treturn nil",
        "}",
    ])
    return "\n".join(lines) + "\n"


def _cs_literal(value: Any) -> str:
    if isinstance(value, tuple) and value and value[0] == "state_field":
        return f'(state.ContainsKey({json.dumps(value[1])}) ? state[{json.dumps(value[1])}]?.ToString() ?? "" : "")'
    if isinstance(value, tuple) and value and value[0] == "state_ref":
        return f'(state.ContainsKey({json.dumps("res_" + value[2])}) ? state[{json.dumps("res_" + value[2])}] : null)'
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        return "new List<object?> { " + ", ".join(_cs_literal(v) for v in value) + " }"
    if isinstance(value, dict):
        items = ", ".join(f"[{json.dumps(str(k))}] = {_cs_literal(v)}" for k, v in value.items())
        return "new Dictionary<string, object?> { " + items + " }"
    return json.dumps(str(value))


def csharp_coverage_node_code(invocations: list[Invocation], *, tag: str) -> str:
    lines = [
        "using System;",
        "using System.Collections.Generic;",
        "using System.Linq;",
        "using System.Threading.Tasks;",
        "",
        "async Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)",
        "{",
        "    var records = new Dictionary<string, object?>();",
        "    object? DeepFind(object? obj, string[] keys)",
        "    {",
        "        if (obj is Dictionary<string, object?> dict)",
        "        {",
        "            foreach (var k in keys)",
        "            {",
        "                if (dict.TryGetValue(k, out var direct) && direct != null) return direct;",
        "            }",
        "            foreach (var v in dict.Values)",
        "            {",
        "                var found = DeepFind(v, keys);",
        "                if (found != null) return found;",
        "            }",
        "        }",
        "        else if (obj is List<object?> list)",
        "        {",
        "            foreach (var item in list)",
        "            {",
        "                var found = DeepFind(item, keys);",
        "                if (found != null) return found;",
        "            }",
        "        }",
        "        return null;",
        "    }",
        "",
    ]
    for idx, inv in enumerate(invocations):
        key = f"{tag}_{idx}"
        kwargs = ", ".join(f"[{json.dumps(k)}] = {_cs_literal(v)}" for k, v in inv.args.items())
        lines.append("    try")
        lines.append("    {")
        lines.append(f"        var _r{idx} = await Capability({json.dumps(inv.capability)}, new Dictionary<string, object?> {{ {kwargs} }});")
        for resource in _produced_resources(inv.produces):
            keys = ", ".join(json.dumps(k) for k in _candidate_keys(resource))
            value = f"DeepFind(_r{idx}, new string[] {{ {keys} }})"
            if resource in ("row_id", "tool_row_id"):
                value = f"((List<object?>){value}!)[0]"
            lines.append(f"        state[{json.dumps('res_' + resource)}] = {value};")
        lines.append(f"        records[{json.dumps(key)}] = new Dictionary<string, object?> {{ [\"ok\"] = true, [\"capability\"] = {json.dumps(inv.capability)} }};")
        lines.append("    }")
        lines.append("    catch (Exception _e)")
        lines.append("    {")
        lines.append(f"        records[{json.dumps(key)}] = new Dictionary<string, object?> {{ [\"ok\"] = false, [\"capability\"] = {json.dumps(inv.capability)}, [\"error\"] = _e.Message.Length > 300 ? _e.Message.Substring(0, 300) : _e.Message }};")
        lines.append("    }")
    lines.append(f"    state[\"covrec_{tag}\"] = records;")
    lines.append("    return new Dictionary<string, object?> { [\"records\"] = records };")
    lines.append("}")
    return "\n".join(lines)


COVERAGE_CODEGEN = {
    "python": python_coverage_node_code,
    "javascript": js_coverage_node_code,
    "typescript": js_coverage_node_code,
    "go": go_coverage_node_code,
    "csharp": csharp_coverage_node_code,
}


def linear_code_graph(sources: dict[str, str], *, language: str) -> dict[str, Any]:
    if not sources:
        raise ValueError("MegaFlow requires at least one node")
    nodes = {
        key: {"node_type": "code", "language": language, "code": code}
        for key, code in sources.items()
    }
    edges = [{"from_node": a, "to_node": b} for a, b in pairwise([*nodes, None])]
    return {"entry": next(iter(nodes)), "nodes": nodes, "edges": edges}


def build_coverage_graph(ordered: list[Invocation], *, language: str) -> dict[str, Any]:
    codegen = COVERAGE_CODEGEN[language]
    batch_size = 40
    sources = {}
    for idx, start in enumerate(range(0, len(ordered), batch_size)):
        node_id = f"cov_{idx}"
        sources[node_id] = codegen(ordered[start:start + batch_size], tag=node_id)
    return linear_code_graph(sources, language=language)
