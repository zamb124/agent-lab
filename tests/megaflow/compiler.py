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
from dataclasses import dataclass
from typing import Any

# ---------------------------------------------------------------------------
# Модель
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CapabilitySpec:
    name: str
    sdk_namespace: str
    sdk_method: str
    schema: dict[str, Any]
    kind: str  # platform | tool


@dataclass
class Invocation:
    """Один вызов capability в mega-graph."""

    capability: str
    sdk_namespace: str
    sdk_method: str
    # literal — python literal; ("state_ref", producer_key, path) — runtime lookup
    args: dict[str, Any]
    produces: str | None = None  # ключ state для результата
    destructive: bool = False
    node_hint: str = "batch"


@dataclass
class CoverageInventory:
    invocations: list[Invocation]
    uncovered: dict[str, str]  # capability -> причина
    total: int

    @property
    def covered_count(self) -> int:
        return len({i.capability for i in self.invocations})


# ---------------------------------------------------------------------------
# Загрузка live manifest
# ---------------------------------------------------------------------------


def specs_from_manifest(caps: list[dict[str, Any]]) -> list[CapabilitySpec]:
    out = []
    for c in caps:
        name = c["name"]
        sdk_ns = c.get("sdk_namespace") or name.split(".", 1)[0]
        sdk_method = c.get("sdk_method") or name.split(".", 1)[-1]
        kind = "tool" if name.startswith("tools.") else "platform"
        out.append(
            CapabilitySpec(
                name=name,
                sdk_namespace=sdk_ns,
                sdk_method=sdk_method,
                schema=c.get("input_schema") if isinstance(c.get("input_schema"), dict) else {},
                kind=kind,
            )
        )
    return out


# ---------------------------------------------------------------------------
# Синтез значений из JSON Schema
# ---------------------------------------------------------------------------

# field-name overrides: точные значения для специальных полей
FIELD_LITERALS: dict[str, Any] = {
    "language": "python",
    "method": "GET",
    "level": "info",
    "column_type": "string",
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
    "original_name": "megaflow.txt",
    "path": "/megaflow",
    "url": "http://127.0.0.1:9001/flows/api/v1/healthz",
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
    "wiki_page_id": "wiki.create_page",
    "wiki_comment_id": "wiki.create_comment",
    "channel_id": "sync.create_channel",
    "root_message_id": "sync.send_message",
    "message_id": "sync.send_message",
    "thread_id": "sync.create_thread",
    "catalog_id": "documents.create_catalog",
    "note_id": "crm.create_note",
    "entity_id": "crm.create_entity",
    "work_queue_id": "worktracker.create_queue",
    "board_id": "worktracker.create_board",
    "namespace_id": "rag.create_namespace",
    "collection_id": "rag.create_namespace",
    "work_item_id": "worktracker.create_manual_task",
    "spreadsheet_id": "tools.sheets_create_spreadsheet",
    "document_id": "documents.create_empty",
    "relationship_id": "crm.create_relationship",
    "row_id": "tables.insert",
    "mailbox_binding_id": "tools.mail_create_mailbox",
}

# producer → дополнительные ресурсы, извлекаемые из того же результата
PRODUCER_EXTRA_RESOURCES: dict[str, list[str]] = {
    "tools.sheets_create_spreadsheet": ["sheet_id"],
    "wiki.create_page": ["wiki_revision_id"],
}

# producer-specific аргументы (required fields producers, не ресурсные ссылки)
PRODUCER_ARGS: dict[str, dict[str, object]] = {
    "crm.create_entity": {"entity_type": "contact", "name": "megaflow entity"},
    "crm.create_note": {"name": "megaflow note", "description": "megaflow note body"},
    "worktracker.create_queue": {"name": "megaflow queue"},
    "worktracker.create_board": {"name": "megaflow board"},
    "sync.create_channel": {"type": "channel"},
    "wiki.create_comment": {"body_markdown": "megaflow comment"},
    "rag.create_namespace": {"name": "megaflow-ns"},
    "documents.create_catalog": {"title": "megaflow catalog"},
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
    "files.create": {"content": "megaflow file body", "original_name": "megaflow-shared.txt"},
    "wiki.create_page": {"title": "megaflow page", "body_markdown": "megaflow body"},
    "worktracker.create": {"title": "megaflow work item"},
    "sync.create_channel": {"name": "megaflow channel"},
}

DESTRUCTIVE_VERBS = ("delete", "cancel", "close", "remove", "archive", "complete")

CONTROL_CAPABILITIES = {
    "flow.ask_user",
    "tools.hitl_operator_task",
}


def is_destructive(capability: str) -> bool:
    tail = capability.split(".")[-1]
    return any(tail.startswith(v) or f"_{v}" in tail for v in DESTRUCTIVE_VERBS)


# ---------------------------------------------------------------------------
# Компилятор
# ---------------------------------------------------------------------------


def compile_invocations(specs: list[CapabilitySpec]) -> CoverageInventory:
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
        schema = spec.schema
        props = schema.get("properties") or {}
        required = schema.get("required") or []
        args: dict[str, Any] = {}
        missing = ""
        for fname in required:
            override = (ARG_OVERRIDES.get(spec.name) or {}).get(fname)
            if override is not None:
                args[fname] = override
                continue
            producer_override = (PRODUCER_ARGS.get(spec.name) or {}).get(fname)
            if producer_override is not None:
                args[fname] = producer_override
                continue
            cap_literal = (CAPABILITY_FIELD_LITERALS.get(spec.name) or {}).get(fname)
            if cap_literal is not None:
                args[fname] = cap_literal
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
            args[fname] = synthesize_value(fname, props.get(fname) or {})
        if missing:
            uncovered[spec.name] = f"unresolvable resource reference in required args: {missing}"
            continue
        is_producer = spec.name in available_producers.values()
        invocations.append(
            Invocation(
                capability=spec.name,
                sdk_namespace=spec.sdk_namespace,
                sdk_method=spec.sdk_method,
                args=args,
                produces=spec.name if is_producer else None,
                destructive=is_destructive(spec.name),
            )
        )
    return CoverageInventory(invocations=invocations, uncovered=uncovered, total=len(specs))


def order_invocations(invocations: list[Invocation]) -> list[Invocation]:
    """Топологический порядок: producer перед consumers по state_ref-зависимостям,
    destructive в хвосте. Циклы разрешаются stable-order fallback."""
    destructive = [i for i in invocations if i.destructive]
    normal = [i for i in invocations if not i.destructive]

    by_cap: dict[str, list[Invocation]] = {}
    for inv in normal:
        by_cap.setdefault(inv.capability, []).append(inv)

    def deps(inv: Invocation) -> set[str]:
        out: set[str] = set()
        for value in inv.args.values():
            if isinstance(value, tuple) and value and value[0] == "state_ref":
                out.add(value[1])
        return out

    ordered: list[Invocation] = []
    emitted: set[str] = set()
    remaining = list(normal)
    guard = len(remaining) * 4 + 10
    while remaining and guard > 0:
        guard -= 1
        progressed = False
        for inv in list(remaining):
            needed = deps(inv) - emitted - {inv.capability}
            needed = {n for n in needed if n in by_cap}
            if not needed:
                ordered.append(inv)
                emitted.add(inv.capability)
                remaining.remove(inv)
                progressed = True
        if not progressed:
            # цикл — emit first remaining stable
            inv = remaining.pop(0)
            ordered.append(inv)
            emitted.add(inv.capability)
    return ordered + destructive


# ---------------------------------------------------------------------------
# Python codegen
# ---------------------------------------------------------------------------


def _resource_for_producer(producer: str) -> str:
    for resource, prod in RESOURCE_PRODUCERS.items():
        if prod == producer:
            return resource
    raise KeyError(producer)


def _candidate_keys(resource: str) -> tuple[str, ...]:
    stripped = resource
    for prefix in ("wiki_", "work_", "root_"):
        if stripped.startswith(prefix):
            stripped = stripped[len(prefix):]
            break
    return (resource, stripped, "id")


def _candidate_keys_repr(resource: str) -> str:
    return ", ".join(repr(k) for k in _candidate_keys(resource))


def _py_expr(value: Any) -> str:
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
        if inv.produces:
            resource = _resource_for_producer(inv.produces)
            lines.append(f"        state['res_{resource}'] = _deep_find(_r, ({_candidate_keys_repr(resource)}))")
            for extra in PRODUCER_EXTRA_RESOURCES.get(inv.produces, []):
                lines.append(f"        state['res_{extra}'] = _deep_find(_r, ({_candidate_keys_repr(extra)}))")
        lines.append(f"        records[{key!r}] = {{'ok': True, 'capability': {inv.capability!r}, 'result_type': type(_r).__name__}}")
        lines.append("    except Exception as _e:")
        lines.append(f"        records[{key!r}] = {{'ok': False, 'capability': {inv.capability!r}, 'error': str(_e)[:300]}}")
    lines.append(f"    state['covrec_{tag}'] = records")
    lines.append("    return {'records': records}")
    return "\n".join(lines)


def chunk_invocations(ordered: list[Invocation], size: int) -> list[list[Invocation]]:
    return [ordered[i : i + size] for i in range(0, len(ordered), size)]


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
        if inv.produces:
            resource = _resource_for_producer(inv.produces)
            keys = ", ".join(json.dumps(k) for k in _candidate_keys(resource))
            lines.append(f"    state['res_{resource}'] = _deepFind(_r{idx}, [{keys}]);")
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
        if inv.produces:
            resource = _resource_for_producer(inv.produces)
            keys = ", ".join(json.dumps(k) for k in _candidate_keys(resource))
            lines.append(f"\t\tstate[{json.dumps('res_' + resource)}] = deepFind(_r{idx}, []string{{{keys}}})")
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
        if inv.produces:
            resource = _resource_for_producer(inv.produces)
            keys = ", ".join(json.dumps(k) for k in _candidate_keys(resource))
            lines.append(f"        state[{json.dumps('res_' + resource)}] = DeepFind(_r{idx}, new string[] {{ {keys} }});")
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
