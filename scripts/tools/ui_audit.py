#!/usr/bin/env python3
"""Discovery UI одним прогоном — очередь рекурсивного цикла frontend-engineer.

Секции отчёта:
  1. tsc         — ошибки `make ui-typecheck`.
  2. Конвейер    — tsc в обязательном пути, сборка UI в dev/test, fail-closed раздача ui-dist.
  3. Сигнатуры   — правила `scripts/gates/frontend/ui_canon_rules.py` (hard и soft) по зонам и топ файлов.
  4. Скрытое     — находки, которые прячут исключения правил (embed closure, pragma `ui-canon: allow`).
  5. Слепота     — пути и маски `.js` в гейтах, конфигах, правилах и скилах при `.ts` на диске;
                   наборы суффиксов с `.js` без `.ts`: такой гейт TS-файлы не видит.
  6. Мосты       — переходные резолверы, shim, import map, vendored-копии npm-пакетов.
  7. Без гейта   — нормы `[без гейта]` в UI-правилах.
  8. Намерение   — честность состояния мутаций (`ui_factories.mdc` § Намерение и исход): reducer пишет
                   итог мутации на `_requested`, мутация `silent: true` без показа `op.error`, намерение
                   в полях компонента, возможности kit (предупреждение при уходе, затянувшееся ожидание).

Отчёт, не гейт: выход 0. Ожидаемый файл или блок отсутствует — исключение: скрипт чинится вместе с кодом.

Запуск: `uv run python -m scripts.tools.ui_audit [--json <path>] [--top N]`.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from scripts.gates.frontend.ui_canon_rules import (
    RULES,
    UiSources,
    blank_comments,
    blank_string_literals,
    iter_findings,
)
from scripts.tools.report_ui_kostyli import scope_of

REPO = Path(__file__).resolve().parents[2]
SELF = Path(__file__).resolve()

UI_ROOTS = (
    REPO / "core/frontend/static/lib",
    *sorted((REPO / "apps").glob("*/ui")),
    REPO / "tests/frontend_core",
    REPO / "tests/ui",
)
SKIP_PARTS = frozenset({"vendor", "node_modules", "ui-dist", "embed-dist", "__pycache__", "assets"})

TOOLING_FILES = (
    REPO / "Makefile",
    REPO / "package.json",
    REPO / "tsconfig.json",
    REPO / "tsconfig.base.json",
    REPO / "vitest.config.ts",
    REPO / "web-test-runner.config.ts",
    REPO / "Dockerfile",
    REPO / "AGENTS.md",
)
TOOLING_DIRS: tuple[tuple[Path, tuple[str, ...]], ...] = (
    (REPO / "scripts", (".py", ".sh", ".ts")),
    (REPO / "mk", (".mk",)),
    (REPO / "core/app", (".py",)),
    (REPO / "apps/frontend/services", (".py",)),
    (REPO / ".cursor/rules", (".mdc",)),
    (REPO / ".cursor/skills", (".md", ".py")),
)

JS_TOKEN = re.compile(r"[A-Za-z0-9_@./*-]*[A-Za-z0-9_*-]\.js\b")
VENDOR_NAME = re.compile(r"(\.min\.js|\.esm\.js|bundle\.js)$")
SUFFIX_SET = re.compile(r"[{(\[]\s*(?:[\"']\.\w+[\"']\s*,\s*)+[\"']\.\w+[\"']\s*,?\s*[})\]]")
SUFFIX_EQ = re.compile(r"suffix\s*==\s*[\"']\.js[\"']")

BRIDGES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("резолвер .js→.ts периода миграции", re.compile(r"\b_?js_or_ts\b")),
    ("мост резолва тестового раннера", re.compile(r"tsSibling|jsToTsSibling|js-to-ts-sibling")),
    ("подмена внутренностей плагина", re.compile(r"\.resolveImport\s*=")),
    ("комментарий о переходном периоде", re.compile(r"[Пп]ериод миграции|при миграции|migration period")),
    ("фолбек точки входа index.ts|index.js", re.compile(r"index\.ts['\"],\s*['\"]index\.js|index\.ts\|index\.js")),
    ("переписывание vendored-путей при сборке", re.compile(r"vendoredDedup|vendoredToNpm")),
    ("shim Lit", re.compile(r"lit-shim")),
    ("импорт vendored-копии npm-пакета", re.compile(r"from\s+['\"][^'\"]*assets/js/(?:lit|marked|centrifuge)/")),
    ("import map при бандле", re.compile(r"type=\"importmap\"")),
)
BRIDGE_SCOPE: tuple[tuple[Path, tuple[str, ...]], ...] = (
    (REPO / "scripts", (".py", ".sh", ".ts")),
    (REPO / "core/app", (".py",)),
    (REPO / "core/frontend/static/lib", (".ts",)),
    (REPO / "core/frontend/pwa", (".js",)),
    *((ui, (".ts", ".html")) for ui in sorted((REPO / "apps").glob("*/ui"))),
)
BRIDGE_FILES = (REPO / "vitest.config.ts", REPO / "web-test-runner.config.ts", REPO / "package.json")

UI_RULES = ("frontend", "ui_factories", "ui_components", "ui_fields", "flow_ui")

INTENT_REDUCER_ROOTS = (
    REPO / "core/frontend/static/lib/events/reducers",
    REPO / "core/frontend/static/lib/events/factories",
    REPO / "core/frontend/static/lib/events/resources",
    *sorted((REPO / "apps").glob("*/ui/events/resources")),
)
INTENT_VIEW_ROOTS = (
    REPO / "core/frontend/static/lib/components",
    *sorted((REPO / "apps").glob("*/ui/pages")),
    *sorted((REPO / "apps").glob("*/ui/modals")),
    *sorted((REPO / "apps").glob("*/ui/components")),
)
WS_EFFECT = REPO / "core/frontend/static/lib/events/effects/ws.effect.ts"
# Ключи slice, которые reducer мутации пишет на `_requested`: ожидание, ошибка, последний запрос, запись намерения.
INTENT_KEY = re.compile(
    r"^(?:(?:busy|pending|loading|saving|submitting)\w*|\w*(?:Busy|Pending|Loading|Saving|InFlight|InProgress|LockEventId)\w*"
    + r"|refreshing|sending|syncing|uploading|deleting|moving|importing|exporting|generating|processing"
    + r"|error\w*|moveErrors|failureStatus|lastRequest\w*|lastListQuery)$"
)
# Значение ключа — сброс (`null`) или статус ожидания (`'validating'`, `{ status: 'pending' }`), а не итог.
PENDING_VALUE = re.compile(r"^\s*null\s*$|^\s*'(?:pending|\w+ing)'\s*$|\b(?:status|state)\s*:\s*'(?:pending|\w+ing)'")
# Локальные команды клиента исполняются без сервера: их итог применяется сразу.
LOCAL_EVENT_PREFIXES = ("UI_", "I18N_", "WS_", "PWA_", "ROUTER_", "THEME_", "STORAGE_")
READ_VERBS = frozenset({
    "list", "load", "get", "search", "fetch", "query", "read", "preview", "stats", "count", "suggest", "lookup",
    "resolve", "facets", "history", "status", "detail", "details", "info", "calculate", "matrix", "isochrone",
    "export", "page", "feed", "summary", "poll", "check", "validate", "estimate", "probe", "tree", "graph", "browse",
    "open", "select", "focus", "watch", "view", "expand", "collapse", "show", "hide",
})
READ_FACTORIES = frozenset({"CursorList", "Facets"})
MUTATION_VERBS = frozenset({
    "create", "update", "remove", "delete", "move", "reorder", "set", "add", "archive", "trash", "send", "assign",
    "claim", "close", "approve", "reject", "toggle", "pin", "unpin", "star", "unstar", "rename", "save", "publish",
    "unpublish", "invite", "revoke", "mark", "seen", "edit", "patch", "transition", "complete", "cancel", "restore",
    "attach", "detach", "link", "unlink", "react", "reaction", "vote", "rank", "submit", "confirm", "accept",
    "decline", "enable", "disable", "grant", "upsert", "clear", "reset", "rotate", "import", "bind", "unbind",
    "join", "leave", "start", "stop", "pause", "resume", "retry", "resend", "apply", "merge", "duplicate", "copy",
    "clone", "write", "change", "switch", "activate", "deactivate", "schedule", "snooze", "subscribe",
    "unsubscribe", "follow", "unfollow", "mute", "unmute", "block", "unblock", "escalate", "release", "lock",
    "unlock", "revert", "undo", "upload", "take", "favorite", "like",
})
EVENT_LABEL = re.compile(r"^[ \t]*case\s+([^:\n]+?)\s*:|\bevent\.type\s*===\s*([\w.]+|'[^'\n]+')", re.M)
DEFAULT_LABEL = re.compile(r"^[ \t]*default\s*:", re.M)
SPREAD_STATE = re.compile(r"\.\.\.state\b")
OBJECT_KEY = re.compile(r"([A-Za-z_]\w*)\s*(?=[:,}])")
FACTORY_CALL = re.compile(r"\bcreate(AsyncOp|CursorList|ResourceCollection|Form|Facets|Slice)\s*(?:<.*?>)?\s*\(")
USE_OP_FIELD = re.compile(r"""\b([A-Za-z_]\w*)\s*(?::[^=;(]+)?=\s*this\.useOp\(\s*(['"])([^'"]+)\2""")
# Оптимистичное применение в компоненте: карта намерения в поле и сразу за ней — отправка мутации.
COMPONENT_INTENT = re.compile(
    r"this\._\w*(?:[Pp]ending|[Oo]ptimistic)\w*\s*=\s*(?:Object\.freeze\()?\{\s*\.\.\.this\._\w*(?:[Pp]ending|[Oo]ptimistic)"
)
COMPONENT_MUTATION_CALL = re.compile(r"\.(?:run|create|update|remove)\(")

Findings = dict[str, list[str]]


@dataclass(frozen=True)
class TscResult:
    exit_code: int
    errors: int
    sample: list[str]


@dataclass(frozen=True)
class RuleSummary:
    severity: str
    count: int
    zones: dict[str, int]
    top_files: dict[str, int]
    fix: str


def rel(path: Path) -> str:
    return path.relative_to(REPO).as_posix()


def require_file(path: Path) -> str:
    if not path.is_file():
        raise FileNotFoundError(f"ui_audit: ожидаемый файл отсутствует — {rel(path)}")
    return path.read_text(encoding="utf-8")


def require_block(text: str, pattern: str, source: str) -> str:
    match = re.search(pattern, text, flags=re.S | re.M)
    if match is None:
        raise ValueError(f"ui_audit: в {source} не найден блок {pattern!r}")
    return match.group(0)


def iter_files(root: Path, suffixes: tuple[str, ...]) -> list[Path]:
    if not root.is_dir():
        raise FileNotFoundError(f"ui_audit: ожидаемый каталог отсутствует — {rel(root)}")
    return sorted(
        p for p in root.rglob("*")
        if p.is_file() and p.suffix in suffixes and not (SKIP_PARTS & set(p.relative_to(REPO).parts))
    )


def ui_source_index() -> tuple[set[str], set[str]]:
    js_names: set[str] = set()
    ts_names: set[str] = set()
    for root in UI_ROOTS:
        for path in iter_files(root, (".js", ".ts")):
            (js_names if path.suffix == ".js" else ts_names).add(path.name)
    return js_names, ts_names


def section_tsc() -> TscResult:
    completed = subprocess.run(
        ["make", "--no-print-directory", "ui-typecheck"],
        cwd=REPO, capture_output=True, text=True, check=False,
    )
    errors = [line for line in completed.stdout.splitlines() if re.search(r"error TS\d+", line)]
    return TscResult(completed.returncode, len(errors), errors[:20])


HELM_CORE_LIB_BEFORE_CORE = re.compile(
    r"- /static/core/lib\n\s*- --static-path-mount\n\s*- core/frontend/embed-dist\n\s*- --static-path-route\n\s*- /static/core\n"
)


def make_target_needs(text: str, target: str, prerequisite: str) -> bool:
    return bool(re.search(rf"^{re.escape(target)}:[^\n]*\b{re.escape(prerequisite)}\b", text, re.M))


def stack_builds_ui(target: str, stack: str) -> bool:
    """Проверяем вызов и тело команды независимо от способа обработки кода возврата."""
    if not re.search(r"^\s*[^#\n]*\bscripts\.testing\.stack up --infra\b", target, re.M):
        return False
    functions = {node.name: node for node in ast.parse(stack).body if isinstance(node, ast.FunctionDef)}
    if not {"main", "cmd_up", "_build_ui"} <= functions.keys():
        return False
    def branch_calls(function: str, condition: str, expression: str) -> bool:
        return any(
            ast.unparse(call) == expression
            for guard in ast.walk(functions[function])
            if isinstance(guard, ast.If) and ast.unparse(guard.test) == condition
            for stmt in guard.body
            for call in ast.walk(stmt)
            if isinstance(call, ast.Call)
        )

    return (
        branch_calls("main", "args.command == 'up'", "cmd_up(infra=args.infra)")
        and branch_calls("cmd_up", "infra", "parallel_setup(build_sandbox, _prepare_database, _build_ui, _build_router)")
        and any(
            ast.unparse(call) == "subprocess.run(['make', '--no-print-directory', 'ui-build'], check=True)"
            for call in ast.walk(functions["_build_ui"]) if isinstance(call, ast.Call)
        )
    )


def section_pipeline() -> dict[str, bool]:
    lint_mk = require_file(REPO / "mk/lint.mk")
    lint_ts = require_block(lint_mk, r"^lint-ts:.*?(?=^\S|\Z)", "mk/lint.mk")
    lint_file = require_block(lint_mk, r"^lint-file:.*?(?=^\S|\Z)", "mk/lint.mk")
    test_up = require_block(require_file(REPO / "mk/test.mk"), r"^test-up:.*?(?=^\S|\Z)", "mk/test.mk")
    stack = require_file(REPO / "scripts/testing/stack.py")
    ui_builder = require_block(require_file(REPO / "Dockerfile"), r"AS ui-builder.*?(?=^FROM |\Z)", "Dockerfile")
    serve = require_block(require_file(REPO / "core/app/spa.py"), r"^def resolve_ui_static_dir\(.*?(?=^def |\Z)", "core/app/spa.py")
    run_py = require_file(REPO / "scripts/dev/run.py")
    helm = require_file(REPO / "deploy/helm/agent-lab/values.yaml")
    gpu_image = require_file(REPO / "Dockerfile.gpu")
    gpu_deployment = require_file(REPO / "deploy/helm/agent-lab/templates/50-gpu/inference.yaml")
    return {
        "tsc в lint-ts (make lint)": bool(re.search(r"ui-typecheck|\btsc\b|typecheck:ui", lint_ts)),
        "tsc в Docker ui-builder": bool(re.search(r"\btsc\b|typecheck:ui", ui_builder)),
        "сборка UI в основном образе": "npm run build:ui" in ui_builder,
        "GPU-исполнитель без сборки и раздачи UI": "apps.inference.main:app" in gpu_image
        and not re.search(r"ui-builder|build:ui|ui-dist|--static-path-", gpu_image + "\n" + gpu_deployment),
        "make app собирает UI (mk/app.mk)": make_target_needs(require_file(REPO / "mk/app.mk"), "app", "ui-build"),
        "esbuild watch в make app (mprocs.yaml)": bool(re.search(r"watch:ui|ui_watch", require_file(REPO / "mprocs.yaml"))),
        "make test-up собирает UI (mk/test.mk)": stack_builds_ui(test_up, stack),
        "make doc собирает UI (импортирует приложения)": make_target_needs(require_file(REPO / "Makefile"), "doc", "ui-build"),
        "make lint <file>.ts": "*.ts)" in lint_file,
        "раздача без ui-dist падает (resolve_ui_static_dir)": "raise" in serve and "return ui_dir" not in serve,
        "granian раздаёт ui-dist, а не исходники ui/ (run.py, Helm)": not re.search(r'"apps/\w+/ui"\)', run_py)
        and not re.search(r"^\s*- apps/\w+/ui$", helm, re.M),
        "embed-dist на /static/core/lib раньше /static/core (run.py, Helm)": run_py.count("CORE_FRONTEND_EMBED,")
        == run_py.count("CORE_FRONTEND_STATIC,")
        > 0
        and len(HELM_CORE_LIB_BEFORE_CORE.findall(helm)) == len(re.findall(r"- /static/core\n", helm)) > 0,
    }


def section_signatures(top: int) -> dict[str, RuleSummary]:
    sources = UiSources()
    out: dict[str, RuleSummary] = {}
    for rule in sorted(RULES, key=lambda r: (r.severity != "hard", r.rule_id)):
        findings = iter_findings(rule, sources)
        if not findings:
            continue
        zones = Counter(scope_of(path) for _, path, _, _ in findings)
        files = Counter(path for _, path, _, _ in findings)
        out[rule.rule_id] = RuleSummary(rule.severity, len(findings), dict(zones.most_common()), dict(files.most_common(top)), rule.fix)
    return out


def section_hidden() -> Findings:
    sources = UiSources()
    hidden: Findings = {}
    for rule in RULES:
        if not rule.exempt_in_embed_closure:
            continue
        shown = {(path, line) for _, path, line, _ in iter_findings(rule, sources)}
        unexempted = replace(rule, exempt_in_embed_closure=False)
        extra = [f"{path}:{line}" for _, path, line, _ in iter_findings(unexempted, sources) if (path, line) not in shown]
        if extra:
            hidden[f"{rule.rule_id} (embed closure)"] = extra
    pragma = re.compile(r"ui-canon:\s*allow\s+(\w+)")
    for root in UI_ROOTS:
        for path in iter_files(root, (".js", ".ts")):
            for match in pragma.finditer(path.read_text(encoding="utf-8")):
                hidden.setdefault(f"{match.group(1)} (pragma)", []).append(rel(path))
    return hidden


def blind_verdict(token: str, js_names: set[str], ts_names: set[str]) -> str | None:
    """Вердикт для пути, имени или маски файла; спецификатор импорта (`@platform/lib/x.js`, `./x.js`) — канон TS ESM."""
    name = token.rsplit("/", 1)[-1]
    if token.startswith(("/", "./", "../", "@platform/")) or VENDOR_NAME.search(name) or token == "index.js":
        return None
    if "*" in token:
        pattern = token if "/" in token else f"**/{token}"
        ts_pattern = pattern.removesuffix(".js") + ".ts"
        bases = (REPO,) if "/" in token and not token.startswith("**") else UI_ROOTS
        js_hits = sum(1 for base in bases for p in base.glob(pattern) if not (SKIP_PARTS & set(p.parts)))
        ts_hits = sum(1 for base in bases for p in base.glob(ts_pattern) if not (SKIP_PARTS & set(p.parts)))
        return "маска находит только .ts" if js_hits == 0 and ts_hits > 0 else None
    if "/" in token:
        for base in (REPO, REPO / "core/frontend/static/lib"):
            js_path = base / token
            if not js_path.exists() and js_path.with_suffix(".ts").exists():
                return "путь .js, на диске .ts"
        return None
    if name not in js_names and name.removesuffix(".js") + ".ts" in ts_names:
        return "имя .js, на диске .ts"
    return None


def section_blind() -> Findings:
    js_names, ts_names = ui_source_index()
    files = [p for p in TOOLING_FILES if p.is_file()]
    for root, suffixes in TOOLING_DIRS:
        files.extend(iter_files(root, suffixes))
    found: Findings = defaultdict(list)
    for path in files:
        if path.resolve() == SELF:
            continue
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            where = f"{rel(path)}:{line_no}"
            for match in JS_TOKEN.finditer(line):
                verdict = blind_verdict(match.group(0), js_names, ts_names)
                if verdict:
                    found[verdict].append(f"{where}: {match.group(0)}")
            if path.suffix in (".py", ".sh", ".ts"):
                for match in SUFFIX_SET.finditer(line):
                    if re.search(r"[\"']\.js[\"']", match.group(0)) and not re.search(r"[\"']\.ts[\"']", match.group(0)):
                        found["набор суффиксов без .ts"].append(f"{where}: {match.group(0)[:80]}")
                # Резолвер TS-спецификатора `./x.js` -> `x.ts` — штатная семантика модулей, не слепое место.
                if SUFFIX_EQ.search(line) and 'with_suffix(".ts")' not in line:
                    found["сравнение suffix == .js"].append(f"{where}: {line.strip()[:80]}")
    return dict(found)


def section_bridges() -> Findings:
    files = [p for p in BRIDGE_FILES if p.is_file()]
    for root, suffixes in BRIDGE_SCOPE:
        files.extend(iter_files(root, suffixes))
    found: Findings = defaultdict(list)
    for path in files:
        if path.resolve() == SELF:
            continue
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for label, pattern in BRIDGES:
                if pattern.search(line):
                    found[label].append(f"{rel(path)}:{line_no}")
    return dict(found)


def section_ungated() -> dict[str, int]:
    return {f"{name}.mdc": require_file(REPO / ".cursor/rules" / f"{name}.mdc").count("[без гейта]") for name in UI_RULES}


def line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def requested_tokens(label: str) -> tuple[str, ...] | None:
    """Токены глагола команды из метки ветки reducer; `None` — метка не серверная команда `_requested`."""
    literal = label.strip().strip("'\"`")
    if literal.endswith("_requested"):
        return tuple(literal.rsplit("/", 1)[-1].removesuffix("_requested").split("_"))
    name = literal.rsplit(".", 1)[-1]
    if name.startswith(LOCAL_EVENT_PREFIXES):
        return None
    if name == "REQUESTED":
        return ()
    if name.endswith("_REQUESTED"):
        return tuple(name.removesuffix("_REQUESTED").lower().split("_"))
    return None


@dataclass(frozen=True)
class FactoryCall:
    kind: str
    start: int
    end: int
    name: str | None
    tokens: tuple[str, ...]
    silent: bool
    reports_error: bool
    reads_only: bool


def call_end(code: str, open_paren: int) -> int:
    depth = 0
    for i in range(open_paren, len(code)):
        if code[i] in "([{":
            depth += 1
        elif code[i] in ")]}":
            depth -= 1
            if depth == 0:
                return i
    raise ValueError(f"ui_audit: нет закрывающей скобки вызова с позиции {open_paren}")


def factory_calls(source: str, code: str) -> list[FactoryCall]:
    """Вызовы `create*` фабрик: имя, токены глагола команды (`commandType`, иначе entity из `name`), `silent`."""
    calls: list[FactoryCall] = []
    for call in FACTORY_CALL.finditer(code):
        open_paren = call.end() - 1
        close = call_end(code, open_paren)
        options = source[open_paren:close]
        name = re.search(r"\bname:\s*'([^']+)'", options)
        command = re.search(r"\bcommandType:\s*'([^']+)'", options)
        if command is not None:
            tokens = tuple(command.group(1).rsplit("/", 1)[-1].removesuffix("_requested").split("_"))
        elif name is not None:
            tokens = tuple(name.group(1).rsplit("/", 1)[-1].split("_"))
        else:
            tokens = ()
        silent = re.search(r"\bsilent:\s*true\b", options) is not None
        mirror = re.search(r"\brestMirror\s*:\s*\{", code[open_paren:close])
        reads_only = call.group(1) in READ_FACTORIES
        if call.group(1) == "AsyncOp" and mirror:
            start = open_paren + mirror.end() - 1
            end = call_end(code, start)
            method = re.search(r"\bmethod\s*:\s*", code[start:end])
            if method:
                reads_only = source[start + method.end():end].startswith(("'GET'", '"GET"'))
        calls.append(
            FactoryCall(
                call.group(1),
                call.start(),
                close,
                name.group(1) if name else None,
                tokens,
                silent,
                _reports_error(source, options),
                reads_only,
            )
        )
    return calls


def _reports_error(source: str, options: str) -> bool:
    """Отказ показан тостом фабрики или текстом на локальном сообщении."""
    if re.search(r"\berrorToastKey\s*:", options):
        return True
    if re.search(r"UI_TOAST_SHOW[\s\S]{0,400}type:\s*'error'", options):
        return True
    if "_toastOnActiveTaskConflict" in options and re.search(
        r"function _toastOnActiveTaskConflict\b[\s\S]{0,1600}type:\s*'error'",
        source,
    ):
        return True
    handler = re.search(r"\bonFailure\s*:\s*([A-Za-z_][A-Za-z0-9_]*)", options)
    if handler is None:
        return False
    name = handler.group(1)
    if re.search(rf"function {name}\b[\s\S]{{0,800}}UI_TOAST_SHOW[\s\S]{{0,300}}type:\s*'error'", source):
        return True
    return (
        re.search(rf"function {name}\b[\s\S]{{0,1500}}optimistic_failed", source) is not None
    )


def written_entries(code: str, start: int, end: int) -> list[tuple[str, int, int]]:
    """Ключ верхнего уровня литерала `{ ...state, key: value }` и границы значения на участке кода без строк."""
    entries: list[tuple[str, int, int]] = []
    for spread in SPREAD_STATE.finditer(code, start, end):
        depth = 0
        expect_key = False
        current: tuple[str, int] | None = None
        i = spread.end()
        while i < end:
            ch = code[i]
            if expect_key and not ch.isspace():
                expect_key = False
                match = OBJECT_KEY.match(code, i)
                if match is not None:
                    value_start = match.end() + 1 if code.startswith(":", match.end()) else match.end()
                    current = (match.group(1), value_start)
                    i = match.end()
                    continue
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif ch == "," and depth == 0:
                if current is not None:
                    entries.append((current[0], current[1], i))
                    current = None
                expect_key = True
            i += 1
        if current is not None:
            entries.append((current[0], current[1], i))
    return entries


def reducer_findings(text: str, filename: str) -> list[str]:
    found: list[str] = []
    source = blank_comments(text)
    code = blank_string_literals(source)
    calls = factory_calls(source, code)
    labels = [(m.start(), m.group(1) or m.group(2)) for m in EVENT_LABEL.finditer(source)]
    bounds = sorted([pos for pos, _ in labels] + [m.start() for m in DEFAULT_LABEL.finditer(source)] + [len(code)])
    for pos, label in labels:
        tokens = requested_tokens(label)
        if tokens is None:
            continue
        owner = min((c for c in calls if c.start < pos < c.end), key=lambda c: c.end - c.start, default=None)
        if not tokens and owner is not None:
            if owner.reads_only:
                continue
            tokens = owner.tokens
        if READ_VERBS.intersection(tokens):
            continue
        end = next(bound for bound in bounds if bound > pos)
        domain = [
            key for key, value_start, value_end in written_entries(code, pos, end)
            if not INTENT_KEY.match(key) and not PENDING_VALUE.search(source[value_start:value_end])
        ]
        if domain:
            found.append(f"{filename}:{line_of(source, pos)}: {label.strip()} → {', '.join(dict.fromkeys(domain))}")
    return found


def intent_reducer_findings() -> list[str]:
    return [
        finding
        for root in INTENT_REDUCER_ROOTS
        for path in iter_files(root, (".ts",))
        for finding in reducer_findings(path.read_text(encoding="utf-8"), rel(path))
    ]


def operation_consumers(source: str) -> list[tuple[str, bool]]:
    """Связываем отказ с контроллером конкретной операции, независимо от имени поля."""
    text = blank_comments(source)
    result: list[tuple[str, bool]] = []
    for match in USE_OP_FIELD.finditer(text):
        status = rf"this\.{re.escape(match.group(1))}\.(?:error|failureStatus|failureCode)\b"
        reports = re.search(status, text) is not None or "requireWorkItemMoveRecords" in text
        result.append((match.group(3), reports))
    return result


def silent_mutation_findings() -> list[str]:
    consumers: dict[str, list[tuple[str, bool]]] = defaultdict(list)
    for root in INTENT_VIEW_ROOTS:
        for path in iter_files(root, (".ts",)):
            for name, reports in operation_consumers(path.read_text(encoding="utf-8")):
                consumers[name].append((rel(path), reports))
    found: list[str] = []
    for root in INTENT_REDUCER_ROOTS:
        for path in iter_files(root, (".ts",)):
            source = blank_comments(path.read_text(encoding="utf-8"))
            for call in factory_calls(source, blank_string_literals(source)):
                if call.kind != "AsyncOp" or call.reads_only or call.name is None or not call.silent:
                    continue
                if call.reports_error:
                    continue
                if not MUTATION_VERBS.intersection(call.tokens):
                    continue
                silent_views = [view for view, shows_error in consumers[call.name] if not shows_error]
                if silent_views or not consumers[call.name]:
                    where = ", ".join(silent_views) if silent_views else "потребитель не найден"
                    found.append(f"{rel(path)}:{line_of(source, call.start)}: {call.name} — op.error не показан: {where}")
    return found


def component_intent_findings() -> list[str]:
    found: list[str] = []
    for root in INTENT_VIEW_ROOTS:
        for path in iter_files(root, (".ts",)):
            source = blank_comments(path.read_text(encoding="utf-8"))
            found.extend(
                f"{rel(path)}:{line_of(source, m.start())}"
                for m in COMPONENT_INTENT.finditer(source)
                if COMPONENT_MUTATION_CALL.search(source, m.end(), m.end() + 400)
            )
    return found


def missing_intent_capabilities() -> list[str]:
    lib = REPO / "core/frontend/static/lib"
    missing: list[str] = []
    if not any("beforeunload" in path.read_text(encoding="utf-8") for path in iter_files(lib, (".ts",))):
        missing.append(f"предупреждение при уходе с неподтверждённой мутацией: beforeunload в {rel(lib)} нет")
    lookup = require_block(
        require_file(WS_EFFECT), r"^function _scheduleTerminalLookup\(.*?(?=^(?:async )?function |\Z)", rel(WS_EFFECT)
    )
    if "dispatch(" not in lookup:
        missing.append(f"сигнал затянувшегося ожидания: _scheduleTerminalLookup в {rel(WS_EFFECT)} не диспатчит событие")
    return missing


def section_intent() -> Findings:
    sections = {
        "reducer мутации пишет итог на _requested": intent_reducer_findings(),
        "мутация silent: true без показа op.error": silent_mutation_findings(),
        "намерение в полях компонента": component_intent_findings(),
        "возможность kit отсутствует": missing_intent_capabilities(),
    }
    return {label: items for label, items in sections.items() if items}


def print_findings(title: str, items: Findings, top: int) -> None:
    print(f"\n== {title}: {sum(len(v) for v in items.values())}")
    for label, lines in sorted(items.items(), key=lambda kv: -len(kv[1])):
        print(f"  {label}: {len(lines)}")
        for line in lines[:top]:
            print(f"    {line}")


class Args(argparse.Namespace):
    json: Path | None = None
    top: int = 5


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    _ = parser.add_argument("--json", type=Path, help="записать полный отчёт в JSON")
    _ = parser.add_argument("--top", type=int, default=5, help="сколько строк печатать на пункт")
    args = parser.parse_args(namespace=Args())

    tsc = section_tsc()
    pipeline = section_pipeline()
    signatures = section_signatures(args.top)
    hidden = section_hidden()
    blind = section_blind()
    bridges = section_bridges()
    ungated = section_ungated()
    intent = section_intent()

    print(f"== tsc: exit={tsc.exit_code} errors={tsc.errors}")
    for line in tsc.sample:
        print(f"    {line}")
    print("\n== Конвейер")
    for label, ok in pipeline.items():
        print(f"  {'OK  ' if ok else 'FAIL'} {label}")
    print("\n== Сигнатуры канона (scripts/gates/frontend/ui_canon_rules.py)")
    for rule_id, summary in signatures.items():
        zones = ", ".join(f"{zone}={n}" for zone, n in list(summary.zones.items())[:6])
        print(f"  [{summary.severity}] {rule_id}: {summary.count}  ({zones})")
        for path, n in summary.top_files.items():
            print(f"      {n:5d}  {path}")
    print_findings("Скрытые исключениями находки", hidden, args.top)
    print_findings("Слепые ссылки гейтов, конфигов и правил", blind, args.top)
    print_findings("Мосты", bridges, args.top)
    print(f"\n== Нормы [без гейта]: {sum(ungated.values())}  " + ", ".join(f"{k}={v}" for k, v in ungated.items()))
    print_findings("Намерение (честность состояния мутаций)", intent, args.top)

    if args.json:
        report = {
            "tsc": asdict(tsc),
            "pipeline": pipeline,
            "signatures": {rule_id: asdict(summary) for rule_id, summary in signatures.items()},
            "hidden": hidden,
            "blind": blind,
            "bridges": bridges,
            "ungated": ungated,
            "intent": intent,
        }
        args.json.parent.mkdir(parents=True, exist_ok=True)
        _ = args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nui_audit: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
