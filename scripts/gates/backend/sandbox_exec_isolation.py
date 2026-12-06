"""Изоляция sandbox exec: database=None у runner, helm без секретов, allowlist библиотек."""

from __future__ import annotations

import re
from pathlib import Path

from scripts.gates.kit import REPO_ROOT, report

_RUNNERS = (
    "apps/sandbox/python/main.py",
    "apps/sandbox/node/main.py",
    "apps/sandbox/go/main.py",
    "apps/sandbox/csharp/main.py",
)
_SECRET_MARKERS = (
    "POSTGRES_PASSWORD",
    "DATABASE__",
    "SECRETS__ENCRYPTION_KEY",
    "S3__",
    "AUTH__JWT_SECRET_KEY",
    "OPENFGA",
)
_LEGACY_HELM_MARKERS = (
    "agentlab.codeRunnerEnv",
    "agentlab.isCodeRunner",
    "code-runner-networkpolicy",
)
_REQUIREMENT_IMPORTS = {
    "pandas": "pandas",
    "numpy": "numpy",
    "python-dateutil": "dateutil",
    "pyyaml": "yaml",
    "openpyxl": "openpyxl",
    "beautifulsoup4": "bs4",
    "defusedxml": "defusedxml",
    "pydantic": "pydantic",
    "jinja2": "jinja2",
    "rapidfuzz": "rapidfuzz",
    "lxml": "lxml",
    "pillow": "PIL",
    "pypdf": "pypdf",
    "pyjwt": "jwt",
    "cryptography": "cryptography",
    "phonenumbers": "phonenumbers",
    "python-docx": "docx",
    "python-pptx": "pptx",
    "reportlab": "reportlab",
    "jsonschema": "jsonschema",
    "markdown": "markdown",
    "croniter": "croniter",
    "segno": "segno",
}
_NODE_TOOLCHAIN_PACKAGES = frozenset({"typescript", "@types/lodash"})


def collect_errors(root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    errors.extend(_runner_mains(root))
    errors.extend(_helm(root))
    errors.extend(_supervisor_env(root))
    errors.extend(_libraries(root))
    return errors


def _runner_mains(root: Path) -> list[str]:
    errors: list[str] = []
    for relative in _RUNNERS:
        text = (root / relative).read_text(encoding="utf-8")
        if "database=None" not in text:
            errors.append(f"{relative}: runner sandbox должен стартовать с database=None")
    return errors


def _helm(root: Path) -> list[str]:
    errors: list[str] = []
    helpers = (root / "deploy/helm/agent-lab/templates/_helpers.tpl").read_text(encoding="utf-8")
    env_match = re.search(
        r'{{- define "agentlab.sandboxExecEnv" -}}(.*?){{- end -}}',
        helpers,
        flags=re.S,
    )
    if env_match is None:
        return ['deploy/helm/agent-lab/templates/_helpers.tpl: нет agentlab.sandboxExecEnv']
    env = env_match.group(1)
    for marker in _SECRET_MARKERS:
        if marker in env:
            errors.append(f"agentlab.sandboxExecEnv содержит секрет платформы: {marker}")
    if "/opt/sandbox/python-site" not in env or "/opt/sandbox/node-modules" not in env:
        errors.append("agentlab.sandboxExecEnv: нет предсобранных sandbox-каталогов")
    for marker in _LEGACY_HELM_MARKERS:
        if marker in helpers:
            errors.append(f"_helpers.tpl: легаси-маркер {marker}")
    deployments = (root / "deploy/helm/agent-lab/templates/30-apps/deployments.yaml").read_text(
        encoding="utf-8"
    )
    if "agentlab.sandboxExecEnv" not in deployments:
        errors.append("deployments.yaml: sandbox deployment не получает agentlab.sandboxExecEnv")
    for marker in _LEGACY_HELM_MARKERS:
        if marker in deployments:
            errors.append(f"deployments.yaml: легаси-маркер {marker}")
    templates_dir = root / "deploy/helm/agent-lab/templates"
    for template in templates_dir.rglob("*.yaml"):
        text = template.read_text(encoding="utf-8")
        if "code-runner" in text or "capability-gateway" in text or "guest-runtime" in text:
            errors.append(f"{template.relative_to(root).as_posix()}: легаси-имя в helm-шаблоне")
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    if "/opt/sandbox/python-site" not in dockerfile or "/opt/sandbox/node-modules" not in dockerfile:
        errors.append("Dockerfile: sandbox-зависимости Python и Node не предсобраны")
    return errors


def _supervisor_env(root: Path) -> list[str]:
    errors: list[str] = []
    process_env = (root / "core/utils/process_env.py").read_text(encoding="utf-8")
    if "_RUNNER_COPIED_KEYS" not in process_env:
        errors.append("process_env.py: нет allowlist _RUNNER_COPIED_KEYS для runner env")
    if 'key.startswith("SANDBOX_EXEC__")' not in process_env:
        errors.append("process_env.py: runner env не копирует SANDBOX_EXEC__ ключи")
    for marker in _SECRET_MARKERS:
        if f'"{marker}' in process_env:
            errors.append(f"process_env.py: runner env копирует секретный ключ {marker}")
    return errors


def _libraries(root: Path) -> list[str]:
    errors: list[str] = []
    libraries = (root / "core/capabilities/sandbox_libraries.py").read_text(encoding="utf-8")
    allowed = _frozenset_literals(libraries, "PYTHON_ALLOWED_IMPORT_ROOTS")
    node_allowed = _frozenset_literals(libraries, "NODE_ALLOWED_PACKAGES")
    requirements = (
        root / "apps/sandbox/python/sandbox-requirements.txt"
    ).read_text(encoding="utf-8")
    for line in requirements.splitlines():
        name = re.split(r"[<>=\s]", line.strip(), maxsplit=1)[0]
        if not name or name.startswith("#"):
            continue
        import_name = _REQUIREMENT_IMPORTS.get(name)
        if import_name is None:
            errors.append(f"sandbox-requirements.txt: нет соответствия import для {name}")
            continue
        if import_name not in allowed:
            errors.append(
                f"sandbox-requirements.txt: {name} ({import_name}) отсутствует в PYTHON_ALLOWED_IMPORT_ROOTS"
            )
    package_text = (
        root / "apps/sandbox/node/sandbox_modules/package.json"
    ).read_text(encoding="utf-8")
    dependencies_match = re.search(r'"dependencies"\s*:\s*\{([^}]*)\}', package_text)
    if dependencies_match is None:
        return [*errors, "sandbox_modules/package.json: нет dependencies"]
    dependency_names: list[str] = []
    for match in re.finditer(r'"([^"]+)"\s*:', dependencies_match.group(1)):
        dependency_names.append(match.group(1))
    for name in dependency_names:
        if name in _NODE_TOOLCHAIN_PACKAGES:
            continue
        if name not in node_allowed:
            errors.append(f"sandbox_modules/package.json: {name} отсутствует в NODE_ALLOWED_PACKAGES")
    for name in ("zod", "cheerio", "yaml", "lodash"):
        if name not in dependency_names or name not in node_allowed:
            errors.append(f"node sandbox: пакет {name} должен быть и в package.json, и в allowlist")
    return errors


def _frozenset_literals(source: str, name: str) -> set[str]:
    match = re.search(rf"{name}: frozenset\[str\] = frozenset\(\s*\{{(.*?)\}}\s*\)", source, flags=re.S)
    if match is None:
        return set()
    return set(re.findall(r'"([^"]+)"', match.group(1)))


def main() -> int:
    return report("sandbox_exec_isolation", collect_errors())


if __name__ == "__main__":
    raise SystemExit(main())
