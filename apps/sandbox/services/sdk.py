"""Исходный код пространств имён SDK из манифеста инструментов."""

from __future__ import annotations

import ast
import json
import re
import textwrap
from pathlib import Path
from typing import Literal, assert_never

from apps.sandbox.services.instrument import instrument
from apps.sandbox.services.syntax import (
    select_function,
    validate_csharp,
    validate_go,
    validate_python_sandbox_ast,
)
from core.capabilities import CapabilityDefinition, CapabilityLanguage, CapabilityManifest

_SDK = Path(__file__).resolve().parents[1] / "sdk"


def interrupt_declaration(language: Literal["python", "node", "go", "csharp"]) -> str:
    return (_SDK / f"{language}.interrupt.tpl").read_text(encoding="utf-8")


def _runtime(language: Literal["python", "node", "go", "csharp"], debug: bool) -> str:
    source = (_SDK / f"{language}.tpl").read_text(encoding="utf-8")
    source = source.replace("FLOW_INTERRUPT_DECLARATION", interrupt_declaration(language))
    hook = (_SDK / f"{language}.debug.tpl").read_text(encoding="utf-8") if debug else ""
    if language == "python":
        return source.replace("FLOW_DEBUG", textwrap.indent(hook, "    "))
    return source + "\n" + hook if debug else source


def sdk_binding(capability: CapabilityDefinition) -> tuple[str, str]:
    root, separator, leaf = capability.name.partition(".")
    if not separator:
        root, leaf = "capabilities", capability.name
    return capability.sdk_namespace or root, capability.sdk_method or leaf


def namespaces(manifest: CapabilityManifest) -> dict[str, dict[str, str]]:
    grouped: dict[str, dict[str, str]] = {}
    for capability in sorted(manifest.capabilities, key=lambda item: item.name):
        namespace, method = sdk_binding(capability)
        methods = grouped.setdefault(namespace, {})
        if method in methods:
            raise ValueError(f"duplicate SDK method {namespace}.{method}")
        methods[method] = capability.name
    return grouped


def go_user(code: str) -> str:
    stripped = code.lstrip()
    if stripped.startswith("package "):
        body = code
    else:
        body = "package main\n\n" + code
    if body.endswith("\n"):
        return body
    return body + "\n"


def sdk_member_name(raw: str) -> str:
    parts: list[str] = []
    current: list[str] = []
    for ch in raw:
        if ch.isalnum():
            current.append(ch)
        elif current:
            parts.append("".join(current))
            current = []
    if current:
        parts.append("".join(current))
    if not parts:
        raise ValueError("invalid SDK method name")
    name = "".join(part[:1].upper() + part[1:] for part in parts)
    if name[:1].isdigit():
        name = f"Call{name}"
    return name


def _namespace_name(raw: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in raw).strip("_")
    if not cleaned:
        raise ValueError("invalid SDK namespace")
    if cleaned[0].isdigit():
        cleaned = f"capabilities_{cleaned}"
    return cleaned[:1].lower() + cleaned[1:]


def go_sdk(manifest: CapabilityManifest) -> str:
    grouped = namespaces(manifest)
    chunks: list[str] = []
    for namespace in sorted(grouped):
        var_name = _namespace_name(namespace)
        type_name = f"{var_name}Namespace"
        chunks.append(f"type {type_name} struct{{}}")
        chunks.append(f"var {var_name} {type_name}")
        chunks.append("")
        chunks.append(
            f"func ({type_name}) Call(method string, kwargs map[string]any) (any, error) {{"
        )
        if namespace == "tools":
            chunks.append('    return Capability("tools." + method, kwargs)')
        else:
            chunks.append("    switch method {")
            for method, capability_name in sorted(grouped[namespace].items()):
                chunks.append(f"    case {json.dumps(method)}:")
                chunks.append(f"        return Capability({json.dumps(capability_name)}, kwargs)")
            chunks.append("    default:")
            chunks.append(
                f"        return nil, UndeclaredCapabilityMethod({json.dumps(namespace)}, method)"
            )
            chunks.append("    }")
        chunks.append("}")
        chunks.append("")
        for method, capability_name in sorted(grouped[namespace].items()):
            go_method = sdk_member_name(method)
            chunks.append(f"func ({type_name}) {go_method}(kwargs map[string]any) (any, error) {{")
            chunks.append(f"    return Capability({json.dumps(capability_name)}, kwargs)")
            chunks.append("}")
            chunks.append("")
    return "\n".join(chunks).strip() + "\n"


def csharp_user(source: str) -> str:
    if re.search(r"\b(class|record|struct)\b", source):
        return source
    using_pattern = re.compile(r"(?m)^\s*using\s+[^;]+;\s*$")
    using_lines = [match.group(0).strip() for match in using_pattern.finditer(source)]
    body = using_pattern.sub("", source).strip()
    indented = textwrap.indent(body, "    ")
    prefix = "\n".join(dict.fromkeys(using_lines))
    if prefix:
        prefix = f"{prefix}\n\n"
    return f"{prefix}public sealed partial class UserCode\n{{\n{indented}\n}}\n"


def csharp_sdk(manifest: CapabilityManifest) -> str:
    grouped = namespaces(manifest)
    chunks = [
        "using System.Collections.Generic;",
        "using System.Threading.Tasks;",
        "",
        "public abstract class CapabilityNamespaceBase",
        "{",
        "    protected Task<object?> CallCapability(string name, Dictionary<string, object?> kwargs) => UserCode.Capability(name, kwargs);",
        "}",
        "",
    ]
    properties: list[str] = []
    for namespace in sorted(grouped):
        property_name = _namespace_name(namespace)
        if property_name in {"class", "namespace", "event", "delegate", "operator", "params"}:
            property_name += "_"
        type_name = f"{sdk_member_name(namespace)}Namespace"
        properties.append(f"    public static {type_name} {property_name} {{ get; }} = new();")
        chunks.append(f"public sealed class {type_name} : CapabilityNamespaceBase")
        chunks.append("{")
        if namespace == "tools":
            chunks.append(
                '    public Task<object?> Call(string method, Dictionary<string, object?> kwargs) => CallCapability("tools." + method, kwargs);'
            )
        else:
            chunks.append(
                "    public Task<object?> Call(string method, Dictionary<string, object?> kwargs)"
            )
            chunks.append("    {")
            chunks.append("        return method switch")
            chunks.append("        {")
            for method, capability_name in sorted(grouped[namespace].items()):
                chunks.append(
                    f"            {json.dumps(method)} => CallCapability({json.dumps(capability_name)}, kwargs),"
                )
            chunks.append(
                f'            _ => throw new System.InvalidOperationException($"capability method is not declared in manifest: {namespace}.{{method}}"),'
            )
            chunks.append("        };")
            chunks.append("    }")
        used_methods: set[str] = {"Call"} if namespace == "tools" else set()
        for method, capability_name in sorted(grouped[namespace].items()):
            csharp_method = sdk_member_name(method)
            if csharp_method in used_methods:
                csharp_method = f"{csharp_method}Capability"
            used_methods.add(csharp_method)
            chunks.append(
                f"    public Task<object?> {csharp_method}(Dictionary<string, object?> kwargs) => CallCapability({json.dumps(capability_name)}, kwargs);"
            )
        chunks.append("}")
        chunks.append("")
    chunks.append("public sealed partial class UserCode")
    chunks.append("{")
    chunks.extend(properties)
    chunks.append("}")
    chunks.append("")
    return "\n".join(chunks)


def function_project(
    language: CapabilityLanguage,
    code: str,
    entrypoint: str | None,
    manifest: CapabilityManifest,
    *, debug: bool = False,
) -> dict[str, bytes]:
    """Полный снимок функции для ProgramBuild. Код и разрешённые имена фиксируются при публикации."""
    entrypoint = select_function(language, code, entrypoint)
    match language:
        case "python":
            methods = namespaces(manifest)
            validate_python_sandbox_ast(ast.parse(code), extra_roots=frozenset(methods))
            declarations = f"SDK = {methods!r}\nENTRYPOINT = {entrypoint!r}\n"
            main = declarations + _runtime("python", debug)
            return {
                "sandbox.toml": b'[invoke]\nkind="cli"\nbootstrap=true\nargv=["python3","program.py"]\ninput="stdin_json"\noutput="json"\n',
                "program.py": main.encode(),
                "user.py": code.encode(),
            }
        case "javascript" | "typescript":
            if debug:
                code = instrument(language, code)
            suffix = "mts" if language == "typescript" else "mjs"
            module = f"user.{suffix}"
            # Синхронная первая зависимость останавливает вычисление графа до назначения.
            launcher = (
                'import { execute } from "./sdk.mjs";\n'
                f'import {{ invokeProgram }} from "./{module}";\n'
                'await execute(invokeProgram);\n'
            )
            sdk = f"const SDK = {json.dumps(namespaces(manifest))};\n" + _runtime("node", debug)
            return {
                "sandbox.toml": b'[invoke]\nkind="cli"\nbootstrap=true\nargv=["node","program.mjs"]\ninput="stdin_json"\noutput="json"\n',
                "program.mjs": launcher.encode(),
                "sdk.mjs": sdk.encode(),
                module: f"{code}\nexport {{ {entrypoint} as invokeProgram }};\n".encode(),
            }
        case "go":
            validate_go(code)
            if debug:
                code = instrument(language, code)
            main = _runtime("go", debug).replace("ENTRYPOINT", entrypoint)
            return {
                "sandbox.toml": b"""[build]
steps = [
  ["/opt/stdlib/compile", "-p", "main", "-importcfg", "/opt/stdlib/imports", "-o", "main.o", "main.go", "user.go"],
  ["/opt/stdlib/link", "-s", "-w", "-importcfg", "/opt/stdlib/imports", "-o", "program", "main.o"],
]
outputs = ["program"]
[invoke]
kind = "cli"
argv = ["./program"]
input = "stdin_json"
output = "json"
""",
                "main.go": (main + "\n" + go_sdk(manifest)).encode(),
                "user.go": go_user(code).encode(),
            }
        case "csharp":
            validate_csharp(code)
            if debug:
                code = instrument(language, code)
            main = _runtime("csharp", debug).replace("ENTRYPOINT", entrypoint)
            parts = (main, csharp_sdk(manifest), csharp_user(code))
            return {
                "sandbox.toml": b"""[build]
steps = [
  ["dotnet", "/opt/roslyn/Compiler.dll", "Launcher.cs", "launcher.dll"],
  ["dotnet", "/opt/roslyn/Compiler.dll", "Main.cs", "program.dll"],
]
outputs = ["launcher.dll", "launcher.runtimeconfig.json", "program.dll"]
[invoke]
kind = "cli"
bootstrap = true
argv = ["dotnet", "launcher.dll"]
input = "stdin_json"
output = "json"
""",
                "Main.cs": "".join(
                    f"namespace Program {{\n{part}\n}}\n" for part in parts
                ).encode(),
                "Launcher.cs": (_SDK / "launcher.cs").read_bytes(),
                "launcher.runtimeconfig.json": (
                    b'{"runtimeOptions":{"tfm":"net10.0","framework":{"name":"Microsoft.NETCore.App","version":"10.0.0"}}}'
                ),
            }
    assert_never(language)
