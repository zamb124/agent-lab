"""Check every fixture and module-level test helper, excluding trivial one-liners."""

import ast
from collections import defaultdict
from importlib.util import resolve_name
from pathlib import Path

from scripts.testing.inventory import declared_tests, fixture_decorator
from tests.fixtures.shared_setup import SharedFixture
from tests.scheduling import GUEST_FIXTURES


def _name(expr: ast.expr) -> str:
    if isinstance(expr, ast.Name):
        return expr.id
    return expr.attr if isinstance(expr, ast.Attribute) else ""


def _manual_state(node: ast.Call, types: set[str]) -> bool:
    call = node.func
    if _name(call) in types:
        return True
    if not isinstance(call, ast.Attribute) or _name(call.value) not in types:
        return False
    if call.attr == "model_construct":
        return True
    if call.attr != "model_validate":
        return False
    # Allow deserialising snapshots, but never patch identity around the factory.
    payload = (
        node.args[0]
        if node.args
        else next((kw.value for kw in node.keywords if kw.arg == "obj"), None)
    )
    if isinstance(payload, ast.Dict):
        return any(
            isinstance(key, ast.Constant) and key.value == "session_id" for key in payload.keys
        )
    return (
        isinstance(payload, ast.Call)
        and _name(payload.func) == "dict"
        and any(kw.arg == "session_id" for kw in payload.keywords)
    )


def _state_wrapper(node: ast.FunctionDef | ast.AsyncFunctionDef, factories: set[str]) -> bool:
    if any(fixture_decorator(decorator) for decorator in node.decorator_list):
        return False
    body = node.body[1:] if ast.get_docstring(node) is not None else node.body
    if len(body) != 1 or not isinstance(body[0], ast.Return):
        return False
    call = body[0].value
    return isinstance(call, ast.Call) and _name(call.func) in factories


def _dependencies(node: ast.Import | ast.ImportFrom, package: str) -> list[str]:
    if isinstance(node, ast.Import):
        return [entry.name for entry in node.names]
    source = resolve_name("." * node.level + (node.module or ""), package)
    return [source, *(f"{source}.{entry.name}" for entry in node.names)]


def test_fixture_bodies_have_one_owner() -> None:
    tests = Path(__file__).resolve().parents[1]
    constructors = {
        "LlmNode": tests / "flows/fixtures/nodes.py",
        "EditorCode": tests / "flows/fixtures/editor.py",
        "EditorExamples": tests / "flows/fixtures/editor.py",
        "EditorTemplates": tests / "flows/fixtures/editor.py",
        "SandboxClient": tests / "fixtures/sandbox.py",
        "SandboxSdk": tests / "fixtures/sandbox.py",
        "ToolVm": tests / "sandbox/conftest.py",
        "GeoRoutingEngine": tests / "geo/conftest.py",
        "GeoRoutingService": tests / "geo/conftest.py",
        "GeoAdminService": tests / "geo/conftest.py",
        "LaraTurn": tests / "flows/conftest.py",
        "LlmNodeRunner": tests / "flows/fixtures/llm_runner.py",
        "GreenMailbox": tests / "core/mail/accounts.py",
        "IMAP4_SSL": tests / "core/mail/greenmail.py",
        "async_playwright": tests / "fixtures/chromium.py",
        "sync_playwright": tests / "fixtures/chromium.py",
        "Browsers": tests / "fixtures/chromium.py",
        "Pages": tests / "ui/conftest.py",
        "DesktopBridge": tests / "ui/desktop/harness.py",
        "EmbedSite": tests / "ui/e2e/conftest.py",
    }
    scope_owners = {
        "router_executable": {tests / "fixtures/router_gateway.py"},
        **dict.fromkeys(("builtin_tool", "library_sdk", "sdk", "sdk_actor", "sdk_manifest"), {tests / "fixtures/sandbox.py"}),
        "signed_tool_actor": {tests / "fixtures/auth.py"},
        "corpus_reader": {tests / "fixtures/file_reader.py"},
        "read_corpus_file": {tests / "fixtures/file_reader.py"},
        "platform_test_scope": {tests / "conftest.py", tests / "ui/conftest.py"},
        "embed_site": {tests / "ui/e2e/conftest.py"},
        "native_sender": {tests / "ui/e2e/native_company.py"},
        "mock_llm_redis": {tests / "conftest.py"},
        "mock_llm_with_queue": {tests / "conftest.py"},
        "mock_llm_capture": {tests / "conftest.py"},
    }
    bypasses: list[str] = []
    publishers: dict[str, list[str]] = defaultdict(list)
    owners: dict[str, list[str]] = defaultdict(list)
    cases: set[str] = set()
    editor_examples: set[str] = set()
    imports: dict[str, list[str]] = defaultdict(list)
    for path in tests.rglob("*.py"):
        source = path.read_bytes()
        tree = ast.parse(source, filename=str(path))
        module = ".".join(path.relative_to(tests.parent).with_suffix("").parts)
        if any(declared_tests(tree.body, module)):
            cases.add(module)
        package = module.rpartition(".")[0]
        module_scope = set(tree.body)
        names = {name: {name} for name in ("ExecutionState", "workflow_state", "SharedFixture", "CodeNode", "router_binary", *constructors)}
        nodes = list(ast.walk(tree))
        for statement in nodes:
            if isinstance(statement, (ast.Import, ast.ImportFrom)):
                for dependency in _dependencies(statement, package):
                    if dependency.startswith("tests."):
                        imports[dependency].append(f"{path.relative_to(tests)}:{statement.lineno}")
            if isinstance(statement, ast.ImportFrom):
                for symbol in statement.names:
                    if symbol.asname and symbol.name in names:
                        names[symbol.name].add(symbol.asname)
        constructor_owners = {
            alias: owner for name, owner in constructors.items() for alias in names[name]
        }
        publishing_fixtures: dict[ast.AST, str] = {}
        for node in nodes:
            if (
                isinstance(node, ast.Subscript)
                and isinstance(node.value, ast.Attribute) and node.value.attr == "hex"
                and isinstance(node.value.value, ast.Call) and _name(node.value.value.func) == "uuid7"
                and isinstance(node.slice, ast.Slice) and node.slice.lower is None
                and isinstance(node.slice.upper, ast.Constant) and isinstance(node.slice.upper.value, int)
                and 0 < node.slice.upper.value <= 12
            ):
                bypasses.append(f"{path.relative_to(tests)}:{node.lineno} UUIDv7 timestamp prefix, use unique_id")
            if (
                isinstance(node, (ast.Call, ast.Subscript))
                and any(
                    isinstance(child, ast.Constant) and child.value == "UI_E2E_USE_LVH_ME"
                    for child in ast.iter_child_nodes(node)
                )
            ):
                bypasses.append(f"{path.relative_to(tests)}:{node.lineno} bypasses AppUI")
            if isinstance(node, (ast.Name, ast.Attribute)) and _name(node) in names["router_binary"]:
                bypasses.append(f"{path.relative_to(tests)}:{node.lineno} use router_executable")
            if isinstance(node, ast.Call):
                call = node.func
                if (
                    isinstance(call, ast.Attribute) and call.attr == "run"
                    and _name(call.value) == "editor_examples"
                ):
                    example = node.args[0]
                    assert isinstance(example, ast.Constant) and isinstance(example.value, str), module
                    editor_examples.add(example.value)
                if (
                    isinstance(call, ast.Attribute) and _name(call.value) == "sandbox_client"
                    and call.attr in {"manifest", "get_documentation", "tool_sources"}
                    and path != tests / "fixtures/sandbox.py"
                ):
                    bypasses.append(f"{module}:{node.lineno} use the shared Sandbox catalog")
                if _name(call) == "sync_all_providers" and publishing_fixtures.get(node) != SharedFixture.synced_live_catalog.name:
                    bypasses.append(f"{module}:{node.lineno} use synced_live_catalog")
                if _name(call) in {"once", "program_id", "catalog"}:
                    step = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "step"), None)
                    if isinstance(step, ast.Attribute) and _name(step.value) in names["SharedFixture"]:
                        publishers[step.attr].append(publishing_fixtures.get(node, f"{module}:{node.lineno}"))
                    elif isinstance(step, ast.Constant) and step.value in SharedFixture:
                        bypasses.append(f"{module}:{node.lineno} use SharedFixture for {step.value}")
                owner = constructor_owners.get(_name(call))
                # The strictness test deliberately constructs a node without a runtime.
                if _name(call) in names["CodeNode"] and any(k.arg == "execution" for k in node.keywords):
                    owner = tests / "flows/fixtures/nodes.py"
                if isinstance(call, ast.Attribute) and call.attr == "build" and _name(call.value) == "node_constructor":
                    owner = tests / "flows/fixtures/nodes.py"
                lifespan = (
                    isinstance(call, ast.Attribute)
                    and call.attr == "lifespan_context"
                    and isinstance(call.value, ast.Attribute)
                    and isinstance(call.value.value, ast.Name)
                    and call.value.value.id.endswith("_app")
                    and call.value.value.id != "voice_app"
                )
                if lifespan or (owner and path != owner) or _manual_state(node, names["ExecutionState"]):
                    bypasses.append(f"{path.relative_to(tests)}:{node.lineno} {ast.unparse(call)}")
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if _state_wrapper(node, names["workflow_state"]):
                bypasses.append(
                    f"{path.relative_to(tests)}:{node.lineno} {node.name} wraps workflow_state"
                )
            statements = node.body[1:] if ast.get_docstring(node) is not None else node.body
            helper = (
                node in module_scope
                and not node.name.startswith("test_")
                and bool(statements)
                and (len(statements) >= 2 or (node.end_lineno or node.lineno) - statements[0].lineno >= 4)
            )
            fixture = next((d for d in node.decorator_list if fixture_decorator(d)), None)
            if fixture:
                name = node.name
                if isinstance(fixture, ast.Call):
                    for arg in fixture.keywords:
                        if arg.arg == "name" and isinstance(arg.value, ast.Constant) and isinstance(arg.value.value, str):
                            name = arg.value.value
                if name in scope_owners and path not in scope_owners[name]:
                    bypasses.append(f"{module}:{node.lineno} overrides shared {name}")
            dependencies = {arg.arg for arg in node.args.args + node.args.kwonlyargs} if fixture else set()
            if "sandbox_client" in dependencies and node.name not in GUEST_FIXTURES and node.name not in {
                SharedFixture.sdk_manifest.name, SharedFixture.sdk_documentation.name,
            }:
                bypasses.append(f"{module}:{node.lineno} classify Sandbox usage for {node.name}")
            if "shared_setup" in dependencies:
                publishing_fixtures.update((child, node.name) for child in ast.walk(node) if isinstance(child, ast.Call))
            if not helper and not fixture:
                continue
            body = ast.dump(ast.Module(body=statements, type_ignores=[]))
            # Empty stores are distinguished by their value contracts, not by the literal {} or [].
            if (
                len(statements) == 1 and isinstance(statements[0], ast.Return)
                and (
                    (isinstance(statements[0].value, ast.Dict) and not statements[0].value.keys)
                    or (isinstance(statements[0].value, ast.List) and not statements[0].value.elts)
                )
                and node.returns is not None
            ):
                body += ast.dump(node.returns)
            owners[body].append(f"{path.relative_to(tests)}:{node.lineno} {node.name}")
    duplicates = [sorted(group) for group in owners.values() if len(group) > 1]
    for case in cases.intersection(imports):
        bypasses.extend(f"{site} imports test module {case}" for site in imports[case])
    from apps.flows.src.code_templates import curated_example_templates
    from core.capabilities import CAPABILITY_LANGUAGES

    for language in CAPABILITY_LANGUAGES:
        expected = {template.id for template in curated_example_templates(language)}
        assert {f"{language}-{name}" for name in editor_examples} == expected
    assert publishers == {step.name: [step.name] for step in SharedFixture}
    assert not bypasses, sorted(bypasses)
    assert not duplicates, sorted(duplicates)
