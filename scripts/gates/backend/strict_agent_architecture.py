#!/usr/bin/env python3
"""Контракт агентной поверхности flows.

Проверки: ``Flow.from_config`` с явными конструктором нод, реестром tools и фабрикой flow;
``getattr(..., default)`` в runtime агента; встроенные ``eval``/``exec`` вне песочницы
Sandbox; литералы trace-атрибутов агента вне канона; рёбра bundles только
``from_node``/``to_node``; UI-контракты reflection, code_agent, observability и истории.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, cast

import yaml

from scripts.gates.kit import REPO_ROOT

PYTHON_STRICT_PATHS: tuple[str, ...] = (
    "apps/flows/src",
    "apps/flows/tools",
    "core/integrations/mcp.py",
    "apps/flows/src/reflection.py",
    "apps/flows/src/state/execution_state.py",
)

FLOW_FROM_CONFIG_PATHS: tuple[str, ...] = (
    "apps/flows/src",
    "tests/flows",
)

JSON_BUNDLE_ROOT = "apps/flows/bundles"

UI_REFLECTION_CONTRACTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("apps/flows/src/models/flow_api.py", ('type="reflection"',)),
    ("apps/flows/ui/_helpers/node-icons.ts", ("reflection:",)),
    (
        "apps/flows/ui/components/editor/flows-node-editor-surface.ts",
        ("../nodes/flows-reflection-node-editor.js", "case 'reflection':"),
    ),
    ("apps/flows/ui/pages/flow-editor-page.ts", ("../components/editor/flows-property-panel.js",)),
    ("core/i18n/translations/en/flows.json", ('"reflection_node_editor"',)),
    ("core/i18n/translations/ru/flows.json", ('"reflection_node_editor"',)),
)

UI_CODE_AGENT_CONTRACTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("apps/flows/src/models/flow_api.py", ('type="code_agent"',)),
    ("apps/flows/ui/_helpers/node-icons.ts", ("code_agent:", "icon: 'code_agent'")),
    (
        "apps/flows/ui/components/editor/flows-node-editor-surface.ts",
        ("../nodes/flows-code-agent-editor.js", "case 'code_agent':"),
    ),
    ("apps/flows/ui/pages/flow-editor-page.ts", ("../components/editor/flows-property-panel.js",)),
    ("core/i18n/translations/en/flows.json", ('"code_agent_editor"', '"section_source"', '"invoke_listen_port"')),
    ("core/i18n/translations/ru/flows.json", ('"code_agent_editor"', '"section_source"', '"invoke_listen_port"')),
    (
        "apps/flows/ui/components/nodes/flows-code-agent-editor.ts",
        (
            'data-testid="code-agent-import-source"',
            "sourceFiles = new FileDropZone(",
            "sourceFiles.renderInput(false, { dataRole: 'code-agent-file' })",
            "sourceFiles.renderInput(false, { dataRole: 'code-agent-folder', directory: true })",
            'data-testid="code-agent-rebuild"',
            'data-testid="code-agent-logs"',
            'data-testid="code-agent-language"',
            'data-testid="code-agent-argv"',
            "invoke_listen_port",
            "openModal('flows.logs'",
        ),
    ),
    (
        "apps/flows/ui/events/resources/code-agent.resource.ts",
        ("flows/code_agent_logs", "/code-agent/logs"),
    ),
    (
        "apps/flows/ui/modals/flows-logs-modal.ts",
        ("guest", "flows/code_agent_logs"),
    ),
)


UI_OBSERVABILITY_CONTRACTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "apps/flows/ui/events/resources/logs.resource.ts",
        (
            "logsByRequestOp",
            "logsBySpanOp",
            "logsByUserOp",
            "/observability/logs/by-request/",
            "/observability/logs/by-span/",
            "/observability/logs/by-user/",
        ),
    ),
    (
        "apps/flows/ui/app/flows-app.ts",
        ("logsByRequestOp", "logsBySpanOp", "logsByUserOp"),
    ),
    (
        "apps/flows/ui/modals/flows-logs-modal.ts",
        ("requestId", "spanId", "userId", "logs_by_request", "logs_by_span", "logs_by_user"),
    ),
    (
        "apps/flows/ui/modals/flows-span-details-modal.ts",
        ("openModal('flows.logs'", "spanId"),
    ),
)

UI_DURABLE_HISTORY_CONTRACTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "apps/flows/ui/events/resources/durable-history.resource.ts",
        (
            "durableHistoryOp",
            "durableBranchesOp",
            "durableStateAtOp",
            "durableForkOp",
            "durableRewindOp",
            "durableRetryFromFailureOp",
            "durableManualPatchOp",
            "/flows/api/v1/tasks/{session_id}/history",
            "/flows/api/v1/tasks/{session_id}/state-at/{sequence}",
            "/flows/api/v1/tasks/{session_id}/retry-from-failure",
            "/flows/api/v1/tasks/{session_id}/manual-patch",
        ),
    ),
    (
        "apps/flows/ui/app/flows-app.ts",
        (
            "durableHistoryOp",
            "durableBranchesOp",
            "durableStateAtOp",
            "durableForkOp",
            "durableRewindOp",
            "durableRetryFromFailureOp",
            "durableManualPatchOp",
        ),
    ),
    (
        "apps/flows/ui/modals/flows-durable-history-modal.ts",
        (
            "flows.durable_history",
            "durable_history_modal.timeline_title",
            "flows/durable_history",
            "flows/durable_fork",
            "flows/durable_rewind",
            "flows/durable_retry_from_failure",
            "flows/durable_manual_patch",
            "durable_history_modal.action_copy_anchor",
            "durable_history_modal.action_patch",
        ),
    ),
    (
        "apps/flows/ui/modals/observability.ts",
        ("import './flows-durable-history-modal.js'", "import './flows-span-details-modal.js'"),
    ),
    ("apps/flows/ui/pages/flow-editor-page.ts", ("import '../modals/observability.js'",)),
    (
        "apps/flows/ui/modals/flows-sessions-modal.ts",
        ("await import('../modals/observability.js')", "openModal('flows.durable_history'", "history_aria", "trace-timeline"),
    ),
    (
        "apps/flows/ui/pages/chat-page.ts",
        ("await import('../modals/observability.js')", "openModal('flows.durable_history'", "btn_history", "trace-timeline"),
    ),
    (
        "apps/flows/ui/modals/flows-span-details-modal.ts",
        (
            "openModal('flows.durable_history'",
            "platform.workflow.session_id",
            "platform.session.agent",
            "action_durable_history",
        ),
    ),
    (
        "core/i18n/translations/en/flows.json",
        ('"durable_history_modal"', '"btn_history"', '"history_aria"', '"action_patch"'),
    ),
    (
        "core/i18n/translations/ru/flows.json",
        ('"durable_history_modal"', '"btn_history"', '"history_aria"', '"action_patch"'),
    ),
)

NEGATIVE_CONTRACT_TESTS: frozenset[str] = frozenset(
    {
        "tests/flows/core/test_runtime_strictness.py",
    }
)

RAW_AGENT_TRACE_ATTRIBUTE = re.compile(
    r"""["']platform\.(workflow|hitl|memory|reflection|mcp)\.""",
)

IN_PROCESS_EXEC_ROOTS: tuple[str, ...] = ("apps", "core")
IN_PROCESS_EXEC_BUILTINS: frozenset[str] = frozenset({"eval", "exec"})
# Пользовательский код исполняет только sandbox. Исходники bundles уходят туда же
# через RemoteSandboxRunner и в процессе платформы не выполняются.
SANDBOX_SOURCE_PREFIXES: tuple[str, ...] = (
    "apps/flows/bundles/",
)


@dataclass(frozen=True)
class Violation:
    path: Path
    lineno: int
    message: str

    def format(self) -> str:
        rel = self.path.relative_to(REPO_ROOT).as_posix()
        return f"{rel}:{self.lineno}: {self.message}"


def _path_candidates(entries: Iterable[str]) -> list[Path]:
    candidates: list[Path] = []
    for entry in entries:
        path = REPO_ROOT / entry
        if path.exists():
            candidates.append(path)
    return candidates


def _iter_files(entries: Iterable[str], suffixes: tuple[str, ...]) -> Iterable[Path]:
    for path in _path_candidates(entries):
        if path.is_file():
            if path.suffix in suffixes:
                yield path
            continue
        for child in path.rglob("*"):
            if child.is_file() and child.suffix in suffixes:
                rel_parts = child.relative_to(REPO_ROOT).parts
                if "__pycache__" not in rel_parts:
                    yield child


def _line_number(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def _is_flow_from_config_call(node: ast.Call) -> bool:
    func = node.func
    if not isinstance(func, ast.Attribute) or func.attr != "from_config":
        return False
    return isinstance(func.value, ast.Name) and func.value.id == "Flow"


def _has_required_from_config_keywords(node: ast.Call) -> bool:
    present = {
        keyword.arg
        for keyword in node.keywords
        if keyword.arg is not None
        and not (
            isinstance(keyword.value, ast.Constant)
            and keyword.value.value is None
        )
    }
    return {"node_constructor", "tool_registry", "flow_factory"} <= present


def _scan_flow_from_config_contract() -> list[Violation]:
    violations: list[Violation] = []
    for path in _iter_files(FLOW_FROM_CONFIG_PATHS, (".py",)):
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel in NEGATIVE_CONTRACT_TESTS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _is_flow_from_config_call(node):
                if not _has_required_from_config_keywords(node):
                    violations.append(
                        Violation(
                            path=path,
                            lineno=node.lineno,
                            message=(
                                "Flow.from_config must pass node_constructor, "
                                "tool_registry and flow_factory"
                            ),
                        )
                    )
    return violations


def _scan_getattr_defaults() -> list[Violation]:
    violations: list[Violation] = []
    for path in _iter_files(PYTHON_STRICT_PATHS, (".py",)):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if not isinstance(node.func, ast.Name) or node.func.id != "getattr":
                continue
            if len(node.args) >= 3:
                violations.append(
                    Violation(
                        path=path,
                        lineno=node.lineno,
                        message="getattr(..., default) is forbidden in strict agent runtime surface",
                    )
                )
    return violations


def in_process_exec_violations(path: Path, source: str) -> list[Violation]:
    tree = ast.parse(source, filename=str(path))
    return [
        Violation(
            path=path,
            lineno=node.lineno,
            message=f"in-process {node.func.id}() is forbidden; user code runs only in Sandbox via RemoteSandboxRunner",
        )
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in IN_PROCESS_EXEC_BUILTINS
    ]


def _scan_in_process_code_execution() -> list[Violation]:
    violations: list[Violation] = []
    for path in _iter_files(IN_PROCESS_EXEC_ROOTS, (".py",)):
        if path.relative_to(REPO_ROOT).as_posix().startswith(SANDBOX_SOURCE_PREFIXES):
            continue
        violations.extend(in_process_exec_violations(path, path.read_text(encoding="utf-8")))
    return violations


def _scan_raw_agent_trace_attribute_literals() -> list[Violation]:
    violations: list[Violation] = []
    for path in _iter_files(PYTHON_STRICT_PATHS, (".py",)):
        text = path.read_text(encoding="utf-8")
        for match in RAW_AGENT_TRACE_ATTRIBUTE.finditer(text):
            violations.append(
                Violation(
                    path=path,
                    lineno=_line_number(text, match.start()),
                    message=(
                        "agent trace attributes must use constants from "
                        "core.tracing.attributes"
                    ),
                )
            )
    return violations


def _walk_json_edges(path: Path, value: object, pointer: str) -> list[Violation]:
    violations: list[Violation] = []
    if isinstance(value, dict):
        edges = value.get("edges")
        if isinstance(edges, list):
            for index, edge in enumerate(edges):
                if not isinstance(edge, dict):
                    continue
                for key in ("from", "to"):
                    if key in edge:
                        violations.append(
                            Violation(
                                path=path,
                                lineno=1,
                                message=(
                                    f"{pointer}/edges/{index}: legacy edge key {key!r} "
                                    "is forbidden; use from_node/to_node"
                                ),
                            )
                        )
        for key, child in value.items():
            violations.extend(_walk_json_edges(path, child, f"{pointer}/{key}"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            violations.extend(_walk_json_edges(path, child, f"{pointer}/{index}"))
    return violations


def _scan_bundle_edge_contracts() -> list[Violation]:
    root = REPO_ROOT / JSON_BUNDLE_ROOT
    if not root.exists():
        return []
    violations: list[Violation] = []
    for path in root.rglob("*"):
        if path.suffix == ".json":
            value = json.loads(path.read_text(encoding="utf-8"))
        elif path.suffix in {".yaml", ".yml"} and path.name.startswith("flow."):
            value = cast(object, yaml.safe_load(path.read_text(encoding="utf-8")))
        else:
            continue
        violations.extend(_walk_json_edges(path, value, ""))
    return violations


def _scan_required_text_contracts(
    contracts: tuple[tuple[str, tuple[str, ...]], ...],
    *,
    message_prefix: str,
) -> list[Violation]:
    violations: list[Violation] = []
    for rel_path, required_tokens in contracts:
        path = REPO_ROOT / rel_path
        if not path.exists():
            violations.append(
                Violation(
                    path=path,
                    lineno=1,
                    message=f"{message_prefix}: required file is missing",
                )
            )
            continue
        text = path.read_text(encoding="utf-8")
        for token in required_tokens:
            if token not in text:
                violations.append(
                    Violation(
                        path=path,
                        lineno=1,
                        message=f"{message_prefix}: missing token {token!r}",
                    )
                )
    return violations


def _scan_observability_ui_contracts() -> list[Violation]:
    violations = _scan_required_text_contracts(
        UI_OBSERVABILITY_CONTRACTS,
        message_prefix="observability UI contract",
    )
    logs_modal = REPO_ROOT / "apps/flows/ui/modals/flows-logs-modal.ts"
    if logs_modal.exists():
        text = logs_modal.read_text(encoding="utf-8")
        for match in re.finditer(r"\bfallback\b", text, flags=re.IGNORECASE):
            violations.append(
                Violation(
                    path=logs_modal,
                    lineno=_line_number(text, match.start()),
                    message="observability UI must resolve trace_id through explicit props or Tempo APIs, not fallback heuristics",
                )
            )
    return violations


def _scan_node_assistant_contracts() -> list[Violation]:
    enums = REPO_ROOT / "apps/flows/src/models/enums.py"
    tree = ast.parse(enums.read_text(encoding="utf-8"), filename=str(enums))
    node_type = next(item for item in tree.body if isinstance(item, ast.ClassDef) and item.name == "NodeType")
    kinds = {
        item.value.value for item in node_type.body
        if isinstance(item, ast.Assign) and isinstance(item.value, ast.Constant) and isinstance(item.value.value, str)
    }
    helper = REPO_ROOT / "apps/flows/ui/_helpers/lara-node-helper.ts"
    source = helper.read_text(encoding="utf-8")
    cases = set(re.findall(r"^\s*case '([a-z_]+)':", source, re.MULTILINE))
    bundle = json.loads((REPO_ROOT / JSON_BUNDLE_ROOT / "lara/flow.json").read_text(encoding="utf-8"))
    branches = {key for key in bundle["branches"] if key.endswith("_helper")}
    targets = set(re.findall(r"return '([a-z_]+_helper)'", source))
    violations: list[Violation] = []
    if cases != kinds:
        violations.append(Violation(helper, 1, f"Lara node types differ from NodeType: {sorted(kinds ^ cases)}"))
    if targets != branches:
        violations.append(Violation(helper, 1, f"Lara branches differ from the bundle: {sorted(branches ^ targets)}"))
    return violations


def _scan_reflection_ui_contracts() -> list[Violation]:
    return _scan_required_text_contracts(
        UI_REFLECTION_CONTRACTS,
        message_prefix="ReflectionNode UI contract",
    )


def _scan_code_agent_ui_contracts() -> list[Violation]:
    return _scan_required_text_contracts(
        UI_CODE_AGENT_CONTRACTS,
        message_prefix="CodeAgentNode UI contract",
    )


def _scan_durable_history_ui_contracts() -> list[Violation]:
    violations = _scan_required_text_contracts(
        UI_DURABLE_HISTORY_CONTRACTS,
        message_prefix="durable history UI contract",
    )
    durable_modal = REPO_ROOT / "apps/flows/ui/modals/flows-durable-history-modal.ts"
    if durable_modal.exists():
        text = durable_modal.read_text(encoding="utf-8")
        for match in re.finditer(r"\bfallback\b", text, flags=re.IGNORECASE):
            violations.append(
                Violation(
                    path=durable_modal,
                    lineno=_line_number(text, match.start()),
                    message="durable history UI must use typed tasks API shapes, not compatibility fallbacks",
                )
            )
    return violations


def state_roundtrip_violations(path: Path, tree: ast.Module) -> Iterable[Violation]:
    """Восстановление из snapshot допустимо, клонирование через собственный dump — нет."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if not isinstance(node.func.value, ast.Name) or node.func.value.id != "ExecutionState":
            continue
        if node.func.attr not in {"model_validate", "model_validate_json"}:
            continue
        source = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "obj"), None)
        if (
            isinstance(source, ast.Call) and isinstance(source.func, ast.Attribute)
            and source.func.attr in {"model_dump", "model_dump_json"}
        ):
            yield Violation(path, node.lineno, "Копируйте ExecutionState через model_copy(deep=True) или fork().")


def router_turn_violations(path: Path, tree: ast.Module) -> Iterable[Violation]:
    """Catch missing explicit Router context at Flows chat and streaming call sites."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in {"chat", "stream"}:
            continue
        match node.func.value:
            case ast.Name(id="llm" | "llm_client") | ast.Attribute(attr="llm" | "llm_client"):
                pass
            case ast.Call(func=ast.Attribute(attr="client_from_ai_model" | "client_from_call_config")):
                pass
            case _:
                continue
        turn = next((kw.value for kw in node.keywords if kw.arg == "flow_turn"), None)
        if turn is None or isinstance(turn, ast.Constant):
            yield Violation(path, node.lineno, "Передайте подписанный ход Router через flow_turn.")


def _scan_flow_dispatch() -> Iterable[Violation]:
    worker = REPO_ROOT / "apps/flows/src/tasks/flow_tasks.py"
    producer = REPO_ROOT / "apps/flows/src/tasks/dispatch.py"
    for path in _iter_files(("apps/flows",), (".py",)):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        yield from state_roundtrip_violations(path, tree)
        yield from router_turn_violations(path, tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and path != producer:
                func = node.func
                name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
                if path == worker and name == "PreparedTaskParams":
                    yield Violation(path, node.lineno, "Воркер передаёт FlowRun из claim() напрямую в канал.")
                if name in {"enqueue", "enqueue_dynamic"}:
                    spec = node.args[0] if node.args else next(
                        (kw.value for kw in node.keywords if kw.arg == "task"), None,
                    )
                    if (
                        (isinstance(spec, ast.Name) and spec.id == "TASK_PROCESS_FLOW")
                        or (isinstance(spec, ast.Attribute) and spec.attr == "TASK_PROCESS_FLOW")
                        or (isinstance(spec, ast.Constant) and spec.value == "process_flow_task")
                    ):
                        yield Violation(path, node.lineno, "Запуск FLOWS только через транзакционную очередь.")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "process_task" and path != worker:
                    yield Violation(path, node.lineno, "Только process_flow_task запускает канал. Вход через A2A.")
            for _, statements in ast.iter_fields(node):
                if not isinstance(statements, list) or len(statements) < 2:
                    continue
                for prev, curr in zip(statements, statements[1:]):
                    if (isinstance(curr, (ast.Assign, ast.Expr)) and isinstance(curr.value, ast.Await)
                            and isinstance(prev, type(curr)) and ast.dump(prev) == ast.dump(curr)):
                        yield Violation(path, curr.lineno, "Два одинаковых await подряд. Проверьте двойное выполнение.")


def collect_violations() -> list[Violation]:
    violations: list[Violation] = []
    violations.extend(_scan_flow_dispatch())
    violations.extend(_scan_flow_from_config_contract())
    violations.extend(_scan_getattr_defaults())
    violations.extend(_scan_in_process_code_execution())
    violations.extend(_scan_raw_agent_trace_attribute_literals())
    violations.extend(_scan_bundle_edge_contracts())
    violations.extend(_scan_node_assistant_contracts())
    violations.extend(_scan_reflection_ui_contracts())
    violations.extend(_scan_code_agent_ui_contracts())
    violations.extend(_scan_observability_ui_contracts())
    violations.extend(_scan_durable_history_ui_contracts())
    return sorted(violations, key=lambda item: (item.path.as_posix(), item.lineno, item.message))


def main() -> int:
    violations = collect_violations()
    if not violations:
        print("check_strict_agent_architecture: OK")
        return 0

    print("check_strict_agent_architecture: FAIL", file=sys.stderr)
    for violation in violations:
        print(violation.format(), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
