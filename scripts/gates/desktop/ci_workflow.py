"""CI Linnex Agent: actions закреплены SHA, тулчейн из файлов, шаги не пропускаются молча.

Проверяет `.github/workflows/desktop-*.yml` и `.github/actions/desktop-*/action.yml`:
`uses:` внешнего action — 40-символьный SHA; Rust ставится из `desktop/rust-toolchain.toml`
(без `dtolnay/rust-toolchain`), Node — из `package.json`; запрещены `continue-on-error`,
`|| true` и `exit 0`; фильтр путей desktop-ci покрывает источники клиентского контракта.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from scripts.build import wire_types
from scripts.gates.kit import REPO_ROOT, report

WORKFLOWS = sorted((REPO_ROOT / ".github" / "workflows").glob("desktop-*.yml"))
ACTIONS = sorted((REPO_ROOT / ".github" / "actions").glob("desktop-*/action.yml"))
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "desktop-ci.yml"
USES = re.compile(r"uses:\s*([^\s#]+)")
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
FORBIDDEN = ("continue-on-error", "|| true", "exit 0", "dtolnay/rust-toolchain", "node-version:")


def _contract_sources() -> list[str]:
    """Файлы, из которых генерируется клиентский контракт, и его выходы."""
    paths = [
        Path(wire_types.__file__),
        wire_types.CLIENT_RUST_PATH,
        wire_types.CLIENT_TS_PATH,
    ]
    return [path.relative_to(REPO_ROOT).as_posix() for path in paths]


def _covered(path: str, filters: list[str]) -> bool:
    for pattern in filters:
        if pattern.endswith("/**") and path.startswith(pattern.removesuffix("**")):
            return True
        if pattern == path:
            return True
    return False


def main() -> int:
    errors: list[str] = []
    for path in [*WORKFLOWS, *ACTIONS]:
        rel = path.relative_to(REPO_ROOT)
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            match = USES.search(line)
            if (
                match is not None
                and not match.group(1).startswith("./")
                and not PINNED.match(match.group(1))
            ):
                errors.append(
                    f"{rel}:{lineno}: {match.group(1)} — закрепите action 40-символьным SHA"
                )
            errors += [
                f"{rel}:{lineno}: `{token}` запрещён" for token in FORBIDDEN if token in line
            ]
    filters = re.findall(r"^\s+- '([^']+)'$", CI_WORKFLOW.read_text(encoding="utf-8"), re.MULTILINE)
    errors += [
        f"{CI_WORKFLOW.relative_to(REPO_ROOT)}: фильтр путей не покрывает {source}"
        for source in _contract_sources()
        if not _covered(source, filters)
    ]
    for name in ("desktop-ci", "desktop-e2e"):
        workflow = (CI_WORKFLOW.parent / f"{name}.yml").read_text(encoding="utf-8")
        for event in (["push", "pull_request"] if name == "desktop-ci" else ["push"]):
            block = workflow.partition(f"\n  {event}:\n")[2]
            paths = re.findall(r"^      - '([^']+)'$", re.split(r"\n  \w", block)[0], re.MULTILINE)
            for source in (
                "core/frontend/static/lib/components/flow-ui-workspace.ts",
                "core/frontend/static/lib/flow-ui/runtime/flow-ui-client.ts",
                "apps/flows/src/services/chat_workspace.py",
                "apps/flows/bundles/lara/flow.json",
                "migrations/flows/0015_chat_history_search.py",
                "tests/ui/desktop/coverage.yaml",
                "tests/ui/e2e/test_flows_director_workspace.py",
                "tests/ui/e2e/director_automation.py",
                "tests/ui/e2e/test_flows_invoice_reconciliation.py",
                "tests/flows/core/state/test_file_replay.py",
                "tests/files/test_concurrent_replace.py",
                "tests/office/test_onlyoffice_sessions.py",
                "core/files/service.py",
                "core/middleware/dev_inter_service_proxy.py",
                "apps/office/api/bff.py",
                "core/scheduler/service.py",
            ):
                if not _covered(source, paths):
                    errors.append(f"{name}/{event}: фильтр путей не покрывает {source}")
            if name == "desktop-ci" and not _covered(".github/actions/desktop-window/action.yml", paths):
                errors.append(f"{name}/{event}: фильтр путей не покрывает desktop-window")
    for name in ("desktop-ci", "desktop-release"):
        workflow = (CI_WORKFLOW.parent / f"{name}.yml").read_text(encoding="utf-8")
        job = "rust" if name == "desktop-ci" else "window"
        section = re.split(r"\n  [\w-]+:", workflow.partition(f"\n  {job}:\n")[2], maxsplit=1)[0]
        if "uses: ./.github/actions/desktop-window" not in section:
            errors.append(f"{name}/{job}: отсутствует проверка нативного окна")
        if name == "desktop-release":
            build = workflow.partition("\n  build:\n")[2].partition("\n    steps:")[0]
            if not re.search(r"^    needs: \[[^\]]*\bwindow\b", build, re.MULTILINE):
                errors.append("desktop-release/build: выпуск должен зависеть от window")
    return report("desktop.ci_workflow", errors)


if __name__ == "__main__":
    sys.exit(main())
