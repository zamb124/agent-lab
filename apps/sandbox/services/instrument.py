"""Точки останова в блоках функций. Смещения Tree-sitter относятся к исходному UTF-8."""

import json
from typing import Literal

from tree_sitter import Node

from apps.sandbox.services.syntax import parse_source

type Language = Literal["go", "csharp", "javascript", "typescript"]


def _names(node: Node) -> list[str]:
    if node.type == "identifier" and node.text:
        return [node.text.decode()] if node.text != b"_" else []
    if node.type in {"formal_parameters", "parameter_list", "variable_declaration", "expression_list"}:
        return [name for child in node.named_children for name in _names(child)]
    if node.type in {"parameter_declaration", "var_spec"}:
        return [name for child in node.children_by_field_name("name") for name in _names(child)]
    if node.type in {"parameter", "required_parameter", "optional_parameter", "variable_declarator"}:
        name = node.child_by_field_name("name") or node.child_by_field_name("pattern")
        return _names(name) if name else []
    return []


def _declared(node: Node) -> list[str]:
    if node.type == "short_var_declaration":
        left = node.child_by_field_name("left")
        return _names(left) if left else []
    if node.type == "var_declaration":
        return [name for child in node.named_children for name in _names(child)]
    if node.type in {"lexical_declaration", "variable_declaration", "local_declaration_statement"}:
        return [name for child in node.named_children for name in _names(child)]
    return []


def _probe(language: Language, line: int, names: list[str], frame: str) -> bytes:
    visible = list(dict.fromkeys(names))[-12:]
    if language == "go":
        fields = ",".join(f'{json.dumps(name)}:{name}' for name in visible)
        return f'linnexDebugLine({line},map[string]any{{{fields}}});'.encode()
    if language == "csharp":
        fields = ",".join(f'[{json.dumps(name)}]={name}' for name in visible)
        return f'{frame}.Line({line},new System.Collections.Generic.Dictionary<string,object?>{{{fields}}});'.encode()
    return f'globalThis.linnexDebugLine({line},{{{",".join(visible)}}});'.encode()


def instrument(language: Language, code: str) -> str:
    source = code.encode()
    points: list[tuple[int, bytes]] = []

    def visit(node: Node, scope: list[str] | None, frame: str = "") -> None:
        params = node.child_by_field_name("parameters")
        body = node.child_by_field_name("body")
        if node.type == "arrow_function" and body:
            params = params or node.child_by_field_name("parameter")
            if body.type != "statement_block":
                names = _names(params) if params else []
                probe = _probe(language, body.start_point.row + 1, names, frame)
                points.append((body.start_byte, b"{" + probe + b"return ("))
                visit(body, names, frame)
                points.append((body.end_byte, b");}"))
                return
        if params and body:
            scope = _names(params)
            if language == "csharp" and body.type == "block":
                frame = f"__linnexFrame{body.start_byte}"
                points.append((body.start_byte + 1, f"using var {frame}=new UserCode.DebugFrame();".encode()))
        if scope is not None and node.type in {
            "statement_list", "statement_block", "block", "switch_section", "switch_case", "switch_default",
        }:
            local = scope.copy()
            if language in ("javascript", "typescript"):
                shadowed = {name for stmt in node.named_children if stmt.type == "lexical_declaration" for name in _declared(stmt)}
                local = [name for name in local if name not in shadowed]
            for statement in node.named_children:
                if statement.type == "expression_statement" and statement.named_children and statement.named_children[0].type == "string":
                    continue
                if statement.type.endswith(("_statement", "_declaration")) and statement.type not in {
                    "function_declaration", "local_function_statement", "empty_statement", "labeled_statement",
                }:
                    points.append((statement.start_byte, _probe(language, statement.start_point.row + 1, local, frame)))
                visit(statement, local, frame)
                local.extend(_declared(statement))
            return
        for child in node.named_children:
            embedded = (
                scope is not None and language != "go"
                and child.type.endswith("_statement") and child.type not in {"empty_statement", "labeled_statement"}
                and (node.type == "else_clause" or child in (
                    body, node.child_by_field_name("consequence"), node.child_by_field_name("alternative"),
                ))
            )
            if embedded and scope is not None:
                points.append((child.start_byte, b"{" + _probe(language, child.start_point.row + 1, scope, frame)))
            visit(child, scope, frame)
            if embedded:
                points.append((child.end_byte, b"}"))

    visit(parse_source(language, code), None)
    if not points:
        raise ValueError("No executable block for debugger")
    parts: list[bytes] = []
    offset = 0
    for position, probe in points:
        parts.extend((source[offset:position], probe))
        offset = position
    parts.append(source[offset:])
    return b"".join(parts).decode()
