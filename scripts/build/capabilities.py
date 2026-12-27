"""Сборка исполняемых каталогов Sandbox из контрактов владельцев."""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path

from apps.flows.src.runners.tool_manifest import tool_capability_definition
from apps.flows.src.tools.base import tool_sdk_method_name
from apps.flows.tools.builtin_catalog import assemble_tools
from apps.flows.tools.builtin_specs import BUILTIN_INDEX
from apps.worktracker.realtime.command_router import (
    capability_definitions as worktracker_definitions,
)
from core.capabilities.catalog import (
    DOMAINS,
    READ_DOMAINS,
    connected_routes,
    read_definitions,
    runtime_definitions,
)
from core.capabilities.models import ToolRoutes
from core.capabilities.reviews import ACTION_STATUS, review_definitions
from scripts.build.agent_sdk import agent_sources, transport_sources

_ROOT = Path(__file__).resolve().parents[2]
_SANDBOX = _ROOT / "apps/sandbox"


def discover_tools(root: Path) -> dict[str, tuple[str, ...]]:
    """Index only module-level platform declarations. Never import bundles or workspace files."""
    modules: dict[str, tuple[str, ...]] = {}
    owners: dict[str, str] = {}
    for folder in ("apps/flows/tools", "apps/flows/src/tools"):
        package = root / folder
        sources = sorted(package.rglob("*.py"))
        if not sources:
            raise ValueError(f"Missing tool sources in {package}")
        for source in sources:
            if source.is_symlink() or not source.resolve().is_relative_to(package.resolve()):
                raise ValueError(f"External tool source {source}")
            tree = ast.parse(source.read_bytes(), filename=str(source))
            module = ".".join(source.relative_to(root).with_suffix("").parts)
            names: list[str] = []
            for node in tree.body:
                if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(
                    node.value, ast.Call
                ):
                    if ast.unparse(node.value.func) != "sandbox_tool":
                        continue
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    if len(targets) != 1 or not isinstance(targets[0], ast.Name):
                        raise ValueError(
                            f"Expected a single tool identifier in {source}:{node.lineno}"
                        )
                    name = targets[0].id
                elif isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) and any(
                    isinstance(item, ast.Call) and ast.unparse(item.func) == "SandboxTool.declare"
                    for item in node.decorator_list
                ):
                    name = node.name
                else:
                    continue
                if source.name == "__init__.py":
                    raise ValueError(f"Declare {name} in a tool module")
                if name in owners:
                    raise ValueError(f"Duplicate tool {name}: {owners[name]} and {module}")
                owners[name] = module
                names.append(name)
            if names:
                modules[module] = tuple(sorted(names))
    if not modules:
        raise ValueError("No standalone tool declarations")
    return dict(sorted(modules.items()))


def catalog_snapshot() -> dict[Path, str]:
    native = runtime_definitions()
    methods = [method.definition for domain in DOMAINS if not domain.tool_only for method in domain]
    platform = [method.definition for domain in DOMAINS if domain.tool_only for method in domain]
    modules = discover_tools(_ROOT)
    catalog = assemble_tools(modules, native)
    connected = [op for domain in READ_DOMAINS for op in domain if op.connected]
    if not connected:
        raise ValueError("Empty connected catalog")
    for op in connected:
        if (
            op.response is None
            or op.response.model_json_schema(mode="serialization") != op.read_definition.output_schema
        ):
            raise ValueError(f"Output schema mismatch for {op.definition.name}")
    if not native or not methods or not catalog or any(not domain.names for domain in DOMAINS):
        raise ValueError("Empty Sandbox, domain or Flows catalog")
    entries = native + methods + worktracker_definitions()
    names: set[str] = set()
    bound: set[str] = set()
    for entry in entries + platform:
        if entry.name in names:
            raise ValueError(f"Duplicate capability {entry.name}")
        names.add(entry.name)
        if entry.tool_id is None:
            continue
        tool = catalog[entry.tool_id]
        if entry.tool_id in bound or tool.has_flow_operation:
            raise ValueError(f"Ambiguous executor for {entry.tool_id}")
        bound.add(entry.tool_id)
        if tool.output_schema != entry.output_schema:
            raise ValueError(f"Result schema mismatch for {entry.name}")
        if tool.parameters_model is None or tool.input_schema != entry.input_schema:
            raise ValueError(f"Schema mismatch for {entry.name}")
    operations = sorted(name for name, tool in catalog.items() if tool.has_flow_operation)
    # A generated tools.* projection references the original schemas when a
    # native capability exists. Only standalone tools need their own schemas.
    mapped = {entry.tool_id for entry in entries if entry.tool_id}
    visible = sorted(key for key, tool in catalog.items() if tool.listed_in_platform_tool_docs)
    routes = ToolRoutes(
        aliases={key: tool_sdk_method_name(key) for key in visible if key in mapped},
        standalone=[
            tool_capability_definition(
                tool_id=key, title=None, description=catalog[key].description,
                input_schema=catalog[key].input_schema, output_schema=catalog[key].result_schema,
                tags=catalog[key].get_tags(),
            ) for key in visible if key not in mapped
        ],
        flows=operations,
        platform=sorted(item.tool_id for item in platform if item.tool_id),
        reads=dict(sorted(connected_routes().items())),
    )
    serialized = [
        entry.model_dump(mode="json", exclude_none=True)
        for entry in sorted(entries, key=lambda item: item.name)
    ]
    return {
        BUILTIN_INDEX: json.dumps(modules, indent=2) + "\n",
        **transport_sources(),
        **agent_sources(
            [*read_definitions().values(), *review_definitions(), ACTION_STATUS]
        ),
        _SANDBOX / "capabilities.json": json.dumps(serialized, ensure_ascii=False, indent=2) + "\n",
        _SANDBOX / "tool_routes.json": routes.model_dump_json(indent=2, exclude_none=True) + "\n",
    }


class _Options(argparse.Namespace):
    check: bool = False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--check", action="store_true")
    check = parser.parse_args(namespace=_Options()).check
    drift = False
    for path, body in catalog_snapshot().items():
        if path.exists() and path.read_bytes() == body.encode():
            continue
        if check:
            print(
                f"{path.name} differs from its declarations. Run python -m scripts.build.capabilities"
            )
            drift = True
        else:
            _ = path.write_bytes(body.encode())
    return int(drift)


if __name__ == "__main__":
    raise SystemExit(main())
