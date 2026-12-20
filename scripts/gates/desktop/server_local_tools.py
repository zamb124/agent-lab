"""Only declarative Sandbox tools in the workspace catalog may address Desktop."""

from __future__ import annotations

import ast
import sys

from scripts.gates.kit import REPO_ROOT, report

FLOWS = REPO_ROOT / "apps" / "flows"
LOCAL_TOOLS = FLOWS / "tools" / "workspace" / "local_tools.py"


def _catalog_errors() -> list[str]:
    errors: list[str] = []
    declared: set[str] = set()
    for path in sorted(FLOWS.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        if path != LOCAL_TOOLS and "local_" not in source:
            continue
        tree = ast.parse(source)
        rel = path.relative_to(REPO_ROOT)
        for node in ast.walk(tree):
            if path == LOCAL_TOOLS and isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
                errors.append(f"{rel}:{node.lineno}: workspace catalog cannot define handlers")
            if not isinstance(node, ast.Call):
                continue
            factory = ast.unparse(node.func)
            options = {kw.arg: kw.value for kw in node.keywords}
            name = options.get("name")
            if not isinstance(name, ast.Constant) or not isinstance(name.value, str) or not name.value.startswith("local_"):
                continue
            if path != LOCAL_TOOLS:
                if factory == "sandbox_tool" or factory.endswith(".declare"):
                    errors.append(f"{rel}:{node.lineno}: local tool outside workspace catalog")
                continue
            tags = options.get("tags")
            if factory != "sandbox_tool" or tags is None or ast.unparse(tags) != "[WORKSPACE_TAG]":
                errors.append(f"{rel}:{node.lineno}: expected sandbox_tool with tags=[WORKSPACE_TAG]")
                continue
            if name.value in declared:
                errors.append(f"{rel}:{node.lineno}: duplicate {name.value}")
            declared.add(name.value)
        if path == LOCAL_TOOLS:
            for node in tree.body:
                if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
                    continue
                args = {kw.arg: kw.value for kw in node.value.keywords}
                target = ast.unparse(node.targets[0])
                binding = args.get("name")
                if target not in declared or not isinstance(binding, ast.Constant) or binding.value != target:
                    errors.append(f"{rel}:{node.lineno}: local tool name and binding must match")
    if not declared:
        errors.append("Empty workspace catalog")
    return errors


def main() -> int:
    return report("desktop.server_local_tools", _catalog_errors())


if __name__ == "__main__":
    sys.exit(main())
