"""Имена доступных функций извлекаются при подготовке, без запуска пользовательского кода."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from typing import Literal

from tree_sitter import Node
from tree_sitter_language_pack import download, downloaded_languages, get_parser

from core.capabilities import CAPABILITY_LANGUAGES, CapabilityLanguage
from core.capabilities.sandbox_libraries import (
    CSHARP_ALLOWED_USINGS,
    PYTHON_FORBIDDEN_ATTR_BUILTIN_NAMES,
    PYTHON_FORBIDDEN_BUILTIN_NAMES,
    PYTHON_FORBIDDEN_DUNDER_NAMES,
    PYTHON_FORBIDDEN_FRAME_ATTRIBUTES,
    is_allowed_go_import,
    is_allowed_python_import,
)


def install_grammars() -> None:
    languages = set(CAPABILITY_LANGUAGES) - {"python"}
    missing = languages.difference(downloaded_languages())
    if missing:
        _ = download(sorted(missing))
    for language in sorted(languages):
        _ = get_parser(language)


def _declarations(node: Node) -> Iterator[Node]:
    for item in node.named_children:
        match item.type:
            case "function_declaration" | "local_function_statement" | "method_declaration":
                yield item
            case "export_statement" | "global_statement" | "lexical_declaration" | "variable_declaration":
                yield from _declarations(item)
            case "variable_declarator":
                value = item.child_by_field_name("value")
                if value and value.type in {"arrow_function", "function_expression"}:
                    yield item
            case "class_declaration":
                name = item.child_by_field_name("name")
                body = item.child_by_field_name("body")
                if name and name.text == b"UserCode" and body:
                    yield from _declarations(body)
            case _:
                continue


def parse_source(language: Literal["go", "csharp", "javascript", "typescript"], code: str) -> Node:
    if language not in downloaded_languages():
        raise RuntimeError(f"missing syntax grammar for {language}")
    root = get_parser(language).parse(code.encode()).root_node
    if root.has_error:
        raise ValueError(f"invalid {language} source")
    return root


def go_imports(code: str) -> list[str]:
    imports: list[str] = []
    for declaration in parse_source("go", code).named_children:
        if declaration.type != "import_declaration":
            continue
        for group in declaration.named_children:
            specs = group.named_children if group.type == "import_spec_list" else [group]
            for spec in specs:
                if spec.type == "comment":
                    continue
                path = spec.child_by_field_name("path")
                if path is None or not path.text:
                    raise ValueError("invalid Go import")
                imports.append(path.text[1:-1].decode())
    return imports


def _function_names(language: CapabilityLanguage, code: str) -> list[str]:
    if language == "python":
        try:
            module = ast.parse(code)
        except SyntaxError as error:
            raise ValueError(f"invalid Python source at line {error.lineno}") from error
        return [item.name for item in module.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))]
    root = parse_source(language, code)
    result: list[str] = []
    for declaration in _declarations(root):
        name = declaration.child_by_field_name("name")
        if name and name.type == "identifier" and name.text:
            result.append(name.text.decode())
    return result


def select_function(language: CapabilityLanguage, code: str, entrypoint: str | None) -> str:
    names = _function_names(language, code)
    if not names:
        raise ValueError("expected a top-level function")
    selected = entrypoint if entrypoint is not None else names[0]
    if names.count(selected) != 1:
        raise ValueError("expected a unique function identifier")
    return selected


class SandboxPolicyViolation(PermissionError):
    """Нарушение правил функции Python SDK."""


def validate_python_sandbox_ast(tree: ast.AST, *, extra_roots: frozenset[str]) -> None:
    io_modules = {
        alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
        for alias in node.names if alias.name == "io"
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not is_allowed_python_import(alias.name, extra_roots):
                    raise SandboxPolicyViolation(
                        f"import is not allowed in SDK: {alias.name}"
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0:
                raise SandboxPolicyViolation("relative imports are not allowed in SDK functions")
            module = node.module or ""
            if module == "io" and any(alias.name in {"open", "*"} for alias in node.names):
                raise SandboxPolicyViolation("io.open is not allowed in SDK")
            if not is_allowed_python_import(module, extra_roots):
                raise SandboxPolicyViolation(
                    f"import is not allowed in SDK: {module}"
                )
        elif isinstance(node, ast.Name):
            if node.id in PYTHON_FORBIDDEN_BUILTIN_NAMES:
                raise SandboxPolicyViolation(
                    f"builtin is not allowed in SDK: {node.id}"
                )
            if node.id in PYTHON_FORBIDDEN_DUNDER_NAMES:
                raise SandboxPolicyViolation(
                    f"dunder name is not allowed in SDK: {node.id}"
                )
        elif isinstance(node, ast.Attribute):
            if node.attr == "open" and isinstance(node.value, ast.Name) and node.value.id in io_modules:
                raise SandboxPolicyViolation("io.open is not allowed in SDK")
            if node.attr in PYTHON_FORBIDDEN_ATTR_BUILTIN_NAMES:
                raise SandboxPolicyViolation(
                    f"attribute is not allowed in SDK: {node.attr}"
                )
            if node.attr in PYTHON_FORBIDDEN_DUNDER_NAMES or node.attr in PYTHON_FORBIDDEN_FRAME_ATTRIBUTES:
                raise SandboxPolicyViolation(
                    f"attribute is not allowed in SDK: {node.attr}"
                )


FORBIDDEN_CSHARP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bSystem\.IO\b"),
    re.compile(r"\bSystem\.Net\b"),
    re.compile(r"\bSystem\.Reflection\b"),
    re.compile(r"\bSystem\.Diagnostics\b"),
    re.compile(r"\bSystem\.Runtime\.InteropServices\b"),
    re.compile(r"\bDllImport\b"),
    re.compile(r"\bProcess\b"),
    re.compile(r"\bDirectory\b"),
    re.compile(r"\bEnvironment\b"),
    re.compile(r"\bAssembly\b"),
    re.compile(r"\bActivator\b"),
    re.compile(r"\bType\.GetType\b"),
    re.compile(r"\bHttpClient\b"),
    re.compile(r"\bSocket\b"),
    re.compile(r"\bSandboxRuntime\b"),
    re.compile(r"\bSystem\.Xml(?!\.Linq)\b"),
    re.compile(r"\bXDocument\.Load(Async)?\b"),
    re.compile(r"\bXElement\.Load(Async)?\b"),
)



def validate_go(code: str) -> None:
    for package in go_imports(code):
        if not is_allowed_go_import(package):
            raise PermissionError(f"go import is not allowed in SDK: {package}")


def _csharp_tokens(node: Node) -> Iterator[str]:
    if node.type == "comment" or node.type.endswith("string_literal") or node.type == "character_literal":
        return
    if not node.children:
        if node.text:
            yield node.text.decode()
        return
    for child in node.children:
        yield from _csharp_tokens(child)


def validate_csharp(code: str) -> None:
    root = parse_source("csharp", code)
    for declaration in root.named_children:
        if declaration.type == "using_directive":
            namespace = "".join(_csharp_tokens(declaration)).removeprefix("using").removesuffix(";")
            if namespace not in CSHARP_ALLOWED_USINGS:
                raise PermissionError(f"csharp using is not allowed in SDK: {namespace}")
    scanned = re.sub(r"\s*\.\s*", ".", " ".join(_csharp_tokens(root)))
    for pattern in FORBIDDEN_CSHARP_PATTERNS:
        if pattern.search(scanned):
            raise PermissionError(f"csharp API is not allowed in SDK: {pattern.pattern}")
