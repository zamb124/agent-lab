"""Граница исполнения Sandbox, окружение дочерних процессов и поставка библиотек."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from scripts.gates.kit import REPO_ROOT, report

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
    errors.extend(_application(root))
    errors.extend(_helm(root))
    errors.extend(_process_boundary(root))
    errors.extend(_libraries(root))
    return errors


def _application(root: Path) -> list[str]:
    errors: list[str] = []
    sandbox = root / "apps/sandbox"
    applications: list[Path] = []
    code_service = sandbox / "services/code.py"
    for path in sandbox.rglob("*.py"):
        if "node_modules" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func).split(".")[-1]
                if name in {"create_service_app", "FastAPI"}:
                    applications.append(path)
                if ast.unparse(node.func) in {"exec", "eval", "builtins.exec", "builtins.eval"}:
                    errors.append(f"{path}:{node.lineno}: execution in the service process")
                if name.endswith("SandboxExecutor") and path != code_service:
                    errors.append(f"{path}:{node.lineno}: only CodeService may create an SDK executor")
            if isinstance(node, ast.ImportFrom) and node.module == "core.clients.sandbox_client":
                errors.append(f"{path}: Sandbox must use its own DI for nested execution")
            if isinstance(node, ast.ImportFrom) and node.module and node.module.endswith(".services.executor"):
                if path != code_service and any(item.name.endswith("SandboxExecutor") for item in node.names):
                    errors.append(f"{path}:{node.lineno}: SDK execution belongs to CodeService")
    if applications != [sandbox / "main.py"]:
        errors.append("Sandbox requires exactly one application in apps/sandbox/main.py")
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


def _process_boundary(root: Path) -> list[str]:
    errors: list[str] = []
    sources = [
        *(root / "apps/sandbox").glob("*/services/executor.py"),
        *(root / "apps/sandbox").glob("*/services/lsp.py"),
        root / "core/capabilities/lsp_session.py",
        root / "core/capabilities/lsp_commands.py",
    ]
    for path in sources:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = ast.unparse(node.func)
            if name in {"child_process_env", "dict"} and (
                name == "child_process_env" or any(ast.unparse(arg) == "os.environ" for arg in node.args)
            ):
                errors.append(f"{path}:{node.lineno}: inherited service environment")
            if name in {"asyncio.create_subprocess_exec", "subprocess.run", "subprocess.Popen"}:
                if not any(k.arg == "env" and ast.unparse(k.value) not in {"None", "os.environ"} for k in node.keywords):
                    errors.append(f"{path}:{node.lineno}: explicit process environment required")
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
