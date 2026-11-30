"""Сервер не исполняет `local_*`: инструмент тега `workspace` только паркует волну клиенту.

Каждый `@tool` в `apps/flows/tools/workspace/local_tools.py` называется как функция, носит
`local_`-имя и тег `WORKSPACE_TAG`, а тело — `_ = state` и `_raise_client_tool_interrupt(...)`.
`local_`-инструмент вне этого модуля запрещён.
"""

from __future__ import annotations

import ast
import sys

from scripts.gates.kit import REPO_ROOT, report

LOCAL_TOOLS = REPO_ROOT / "apps" / "flows" / "tools" / "workspace" / "local_tools.py"
FLOWS = REPO_ROOT / "apps" / "flows"
INTERRUPT_HELPER = "_raise_client_tool_interrupt"


def _tool_decorator(function: ast.AsyncFunctionDef | ast.FunctionDef) -> ast.Call | None:
    for decorator in function.decorator_list:
        if (
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Name)
            and decorator.func.id == "tool"
        ):
            return decorator
    return None


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _body_parks_wave(function: ast.AsyncFunctionDef | ast.FunctionDef) -> bool:
    statements = [
        node
        for node in function.body
        if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
    ]
    if len(statements) != 2:
        return False
    discard, park = statements
    discards_state = (
        isinstance(discard, ast.Assign)
        and isinstance(discard.value, ast.Name)
        and discard.value.id == "state"
    )
    parks = (
        isinstance(park, ast.Expr)
        and isinstance(park.value, ast.Call)
        and isinstance(park.value.func, ast.Name)
        and park.value.func.id == INTERRUPT_HELPER
    )
    return discards_state and parks


def _catalog_errors() -> list[str]:
    errors: list[str] = []
    rel = LOCAL_TOOLS.relative_to(REPO_ROOT)
    for node in ast.parse(LOCAL_TOOLS.read_text(encoding="utf-8")).body:
        if not isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
            continue
        decorator = _tool_decorator(node)
        if decorator is None:
            continue
        name = _keyword(decorator, "name")
        tags = _keyword(decorator, "tags")
        if not (
            isinstance(name, ast.Constant)
            and name.value == node.name
            and node.name.startswith("local_")
        ):
            errors.append(
                f"{rel}:{node.lineno}: {node.name} — name совпадает с функцией и начинается с local_"
            )
        if not (
            isinstance(tags, ast.List)
            and [ast.unparse(tag) for tag in tags.elts] == ["WORKSPACE_TAG"]
        ):
            errors.append(f"{rel}:{node.lineno}: {node.name} — tags=[WORKSPACE_TAG]")
        if not _body_parks_wave(node):
            errors.append(
                f"{rel}:{node.lineno}: {node.name} — тело только паркует волну ({INTERRUPT_HELPER})"
            )
    return errors


def _foreign_errors() -> list[str]:
    errors: list[str] = []
    for path in sorted(FLOWS.rglob("*.py")):
        if path == LOCAL_TOOLS:
            continue
        source = path.read_text(encoding="utf-8")
        if 'name="local_' not in source:
            continue
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
                continue
            decorator = _tool_decorator(node)
            name = None if decorator is None else _keyword(decorator, "name")
            if isinstance(name, ast.Constant) and str(name.value).startswith("local_"):
                errors.append(
                    f"{path.relative_to(REPO_ROOT)}:{node.lineno}: local_-инструмент вне {LOCAL_TOOLS.relative_to(REPO_ROOT)}"
                )
    return errors


def main() -> int:
    return report("desktop.server_local_tools", _catalog_errors() + _foreign_errors())


if __name__ == "__main__":
    sys.exit(main())
