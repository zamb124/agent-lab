#!/usr/bin/env python3
"""CI gate: builtin tool parameter schema strictness and tools import canon."""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import cast

import yaml
from pydantic import TypeAdapter

from apps.flows.src.services.tool_definition_builder import build_tool_definition_from_base_tool
from apps.flows.tools.builtin_catalog import builtin_tools
from core.capabilities.models import CapabilityDefinition, ToolRoutes
from core.types import parse_json_object, require_json_object
from scripts.build.capabilities import catalog_snapshot
from scripts.gates.kit import REPO_ROOT

TOOLS_DIR = REPO_ROOT / "apps" / "flows" / "tools"

FORBIDDEN_IMPORT_MODULES: frozenset[str] = frozenset(
    {
        "apps.flows.src.services.platform_facades",
        "apps.flows.src.services.worktracker_ports",
        "apps.flows.src.services.flows_editor_port",
        "apps.flows.src.clients.networkle_client",
        "apps.flows.src.clients.files_client",
        "apps.flows.src.clients.runtime_deps",
    }
)

FORBIDDEN_IMPORT_NAMES: frozenset[str] = frozenset(
    {
        "WorktrackerToolPort",
        "FlowsEditorPort",
        "TeamDirectoryFacade",
        "DeviceTunnelFacade",
        "get_worktracker_tool_port",
        "get_schedule_service",
        "get_team_directory_facade",
        "get_device_tunnel_facade",
        "get_text_transform_service",
        "get_file_bytes",
        "get_agent_skill_service",
        "get_hitl_work_item_service",
        "get_lara_facade",
        "resolve_google_workspace_auth",
    }
)


def _required_sources(root: Path, pattern: str) -> list[Path]:
    paths = sorted(path for path in root.rglob(pattern) if path.is_file())
    if not paths:
        raise ValueError(f"No files matching {pattern} in {root}")
    return paths


def _bundle_call_errors(parameters: dict[str, set[str]]) -> list[str]:
    """Check explicit Python call arguments against the same schemas exposed to agents."""
    issues: list[str] = []
    for manifest in _required_sources(REPO_ROOT / "apps/flows/bundles", "flow.yaml"):
        text = manifest.read_text(encoding="utf-8")
        if "tools." not in text and "files." not in text:
            continue
        bundle = require_json_object(cast(object, yaml.safe_load(text)), str(manifest))
        nodes = require_json_object(bundle.get("nodes", {}), "bundle.nodes")
        for key, raw_node in nodes.items():
            node = require_json_object(raw_node, f"bundle.nodes.{key}")
            if node.get("node_type") != "code" or node.get("language", "python") != "python":
                continue
            source = node.get("code")
            if not isinstance(source, str):
                continue
            location = f"{manifest.relative_to(REPO_ROOT)}:{key}"
            for call in ast.walk(ast.parse(source, filename=location)):
                if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
                    continue
                if not isinstance(call.func.value, ast.Name):
                    continue
                name = f"{call.func.value.id}.{call.func.attr}"
                if name not in parameters:
                    continue
                for keyword in call.keywords:
                    if keyword.arg and keyword.arg not in parameters[name]:
                        issues.append(f"{location}:{call.lineno}: {name} has no parameter {keyword.arg!r}")
    return issues


def _collect_schema_errors() -> list[str]:
    hard_errors: list[str] = []
    for path, snapshot in catalog_snapshot().items():
        if not path.is_file() or path.read_bytes() != snapshot.encode():
            hard_errors.append(f"{path.name}: run python -m scripts.build.capabilities")
    definitions = TypeAdapter(list[CapabilityDefinition]).validate_json(
        (REPO_ROOT / "apps/sandbox/capabilities.json").read_bytes()
    )
    if not definitions:
        raise ValueError("Empty capability catalog")
    read = next(item for item in definitions if item.name == "files.read")
    calls = {"files.read": set(require_json_object(read.input_schema["properties"], "files.read"))}

    routes = ToolRoutes.model_validate_json(
        (REPO_ROOT / "apps/sandbox/tool_routes.json").read_bytes()
    )
    flow_operations = routes.flows
    if not flow_operations or not routes.platform or set(flow_operations) & set(routes.platform):
        hard_errors.append("Missing or ambiguous tool routes")
    if flow_operations != sorted(set(flow_operations)):
        hard_errors.append("Expected unique sorted flow operations")
    declared_operations: set[str] = set()
    bindings: dict[str, CapabilityDefinition] = {}
    for definition in definitions:
        if definition.tool_id:
            if definition.tool_id in bindings:
                hard_errors.append(f"{definition.tool_id}: duplicate capability binding")
            bindings[definition.tool_id] = definition
    catalog = builtin_tools()
    if not catalog:
        raise ValueError("Empty builtin catalog")
    for locale in ("ru", "en"):
        texts = parse_json_object(
            (REPO_ROOT / "core/i18n/translations" / locale / "flow_ui.json").read_text(), "flow_ui",
        )
        labels = {key.removeprefix("tool_title_") for key, value in texts.items()
                  if key.startswith("tool_title_") and isinstance(value, str) and value.strip()}
        for name in sorted(labels.symmetric_difference(catalog)):
            hard_errors.append(f"{name}: tool titles and builtin catalog disagree in {locale}")
    for tool_id, tool in catalog.items():
        contract = build_tool_definition_from_base_tool(tool)
        if tool.has_flow_operation:
            declared_operations.add(tool_id)
        operation = bindings.pop(tool_id, None)
        if operation:
            if tool.has_flow_operation:
                hard_errors.append(f"{tool_id}: {operation.name} must be bound directly to Sandbox")
            if contract.canonical_input_schema != operation.input_schema:
                hard_errors.append(f"{tool_id}: input schema differs from {operation.name}")
            if contract.canonical_output_schema != operation.output_schema:
                hard_errors.append(f"{tool_id}: output schema differs from {operation.name}")

        schema = tool.parameters

        if schema.get("type") != "object":
            hard_errors.append(f"{tool_id}: parameters root type must be object, got {schema.get('type')!r}")
            continue

        if schema.get("additionalProperties") is not False:
            hard_errors.append(
                (
                    f"{tool_id}: parameters root must set additionalProperties=false "
                    "(use Pydantic parameters_model with extra='forbid')"
                )
            )

        raw_properties = schema.get("properties")
        if not isinstance(raw_properties, dict):
            hard_errors.append(f"{tool_id}: parameters.properties must be an object")
            continue

        properties = require_json_object(raw_properties, f"{tool_id}.parameters.properties")
        if schema.get("additionalProperties") is False:
            calls[f"tools.{tool_id}"] = set(properties)
        for property_name, property_schema in properties.items():
            if not isinstance(property_schema, dict):
                hard_errors.append(f"{tool_id}: property {property_name!r} must be object schema")
                continue
            if not property_schema.get("description"):
                hard_errors.append(f"{tool_id}: property {property_name!r} missing description")

    for tool_id in sorted(declared_operations.symmetric_difference(flow_operations)):
        hard_errors.append(f"{tool_id}: Sandbox and Flows disagree on the operation")
    for tool_id, operation in bindings.items():
        hard_errors.append(f"{operation.name}: missing tool {tool_id}")
    hard_errors.extend(_bundle_call_errors(calls))
    return hard_errors


def _collect_tools_dir_violations() -> list[str]:
    errors: list[str] = []
    forbidden_calls = FORBIDDEN_IMPORT_NAMES | {"ServiceClient"}
    for path in _required_sources(TOOLS_DIR, "*.py"):
        rel = path.relative_to(REPO_ROOT)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(rel))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
                if name in forbidden_calls:
                    errors.append(f"{rel}:{node.lineno}: forbidden call {name}()")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in FORBIDDEN_IMPORT_MODULES:
                        errors.append(f"{rel}:{node.lineno}: forbidden import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.module in FORBIDDEN_IMPORT_MODULES:
                    errors.append(f"{rel}:{node.lineno}: forbidden import {node.module}")
                for alias in node.names:
                    if alias.name in FORBIDDEN_IMPORT_NAMES:
                        errors.append(f"{rel}:{node.lineno}: forbidden import {alias.name}")
    return errors


def main() -> int:
    hard_errors = _collect_schema_errors() + _collect_tools_dir_violations()

    if hard_errors:
        print(f"check_tool_contracts: FAIL ({len(hard_errors)} issue(s))", file=sys.stderr)
        for message in hard_errors:
            print(f"  {message}", file=sys.stderr)
        return 1

    print(f"check_tool_contracts: OK ({len(builtin_tools())} builtins)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
