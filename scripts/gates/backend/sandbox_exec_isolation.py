"""Граница исполнения Sandbox, окружение дочерних процессов и поставка библиотек."""

from __future__ import annotations

import ast
import hashlib
import json
import re
import tomllib
from pathlib import Path

from core.types import require_json_object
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
    errors.extend(check_guest_release(root))
    errors.extend(_helm(root))
    errors.extend(_process_boundary(root))
    errors.extend(_node_profile(root))
    errors.extend(_libraries(root))
    errors.extend(_function_policy(root))
    return errors


def check_guest_release(root: Path) -> list[str]:
    guest = root / "apps/sandbox/guest"
    errors: list[str] = []
    for path in guest.rglob("*"):
        if path.relative_to(guest).parts[0] == "examples":
            continue
        if path.name in {"go.mod", "Cargo.toml", "main.rs"} and path not in {
            guest / "Cargo.toml", guest / "src/main.rs",
        }:
            errors.append(f"{path}: unexpected guest entry point")
    for name in ("Cargo.toml", "src/main.rs"):
        if not (guest / name).is_file():
            errors.append(f"{guest / name}: missing guest source")
    digests: set[str] = set()
    for name, directory in (("sdk-arm64", "sdk"), ("environments", "environments")):
        manifest = root / f"docs/research/sandbox/{name}.sha256"
        environments: set[str] = set()
        binaries: set[str] = set()
        for line in manifest.read_text(encoding="utf-8").splitlines():
            digest, _, filename = line.partition("  ")
            if not re.fullmatch(r"[0-9a-f]{64}", digest) or not filename:
                errors.append(f"{manifest}: invalid checksum")
                continue
            if not filename.startswith(directory + "/"):
                continue
            folder, _, leaf = filename.rpartition("/")
            environments.add(folder)
            if leaf == "task-arm64":
                binaries.add(folder)
                digests.add(digest)
        if not environments or environments != binaries:
            errors.append(f"{manifest}: each environment must include the guest")
    if len(digests) != 1:
        errors.append("Sandbox ARM64 environments require one guest digest")
    return errors


def _function_policy(root: Path) -> list[str]:
    """Both SDK publication paths must use the shared resource policy."""
    errors: list[str] = []
    for path in ("apps/flows/src/runners/remote.py", "core/capabilities/sandbox_codegen.py"):
        for node in ast.walk(ast.parse((root / path).read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            if node.func.id == "CodeValidationRequest":
                policy = next((kw.value for kw in node.keywords if kw.arg == "sandbox"), None)
                if not (isinstance(policy, ast.Call) and isinstance(policy.func, ast.Name)
                        and policy.func.id == "function_sandbox_policy"):
                    errors.append(f"{path}:{node.lineno}: use function_sandbox_policy for SDK functions")
    return errors


def check_kata_profile(profile: bytes) -> list[str]:
    errors: list[str] = []
    try:
        config = require_json_object(tomllib.loads(profile.decode()))
        hypervisor = require_json_object(config["hypervisor"])
        clh = require_json_object(hypervisor["clh"])
        kernel = clh["kernel_params"]
        if not isinstance(kernel, str):
            return ["invalid Kata kernel parameters"]
        params = kernel.split()
        runtime = require_json_object(config["runtime"])
        if [arg for arg in params if arg.startswith("init=")] != ["init=/usr/bin/kata-agent"]:
            errors.append("Kata requires kata-agent as PID 1")
        if runtime["hypervisor_name"] != "clh" or runtime["agent_name"] != "kata":
            errors.append("Kata requires Cloud Hypervisor and kata-agent")
        if runtime["internetworking_model"] != "none" or runtime["disable_new_netns"] is not False:
            errors.append("Kata requires a private network namespace without external interfaces")
        if clh["disable_seccomp"] is not False or clh["enable_annotations"] != []:
            errors.append("Kata requires seccomp and a fixed hypervisor configuration")
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        errors.append(f"invalid Kata profile: {exc}")
    return errors


def _node_profile(root: Path) -> list[str]:
    profile = root / "deploy/sandbox/configuration-clh-runtime-rs.toml"
    errors = check_kata_profile(profile.read_bytes())
    try:
        slots = tomllib.loads((profile.parent / "capacity.toml").read_text())["slots"]
        vcpus = tomllib.loads(profile.read_text())["hypervisor"]["clh"]["default_vcpus"]
        unit = (profile.parent / "linnex-worker.service").read_text()
        quotas = re.findall(r"^CPUQuota=(\d+)%$", unit, re.MULTILINE)
        if len(quotas) != 1 or int(quotas[0]) < 100 * slots * vcpus:
            errors.append("Sandbox worker CPU quota must cover all simultaneous guest vCPUs")
    except (KeyError, TypeError, ValueError) as exc:
        errors.append(f"invalid Sandbox capacity: {exc}")
    checksums = (root / "docs/research/sandbox/kata-arm64.sha256").read_text().splitlines()
    for path, destination in (
        (profile, "/etc/kata-containers/runtime-rs/configuration.toml"),
        (root / "deploy/sandbox/linnex-worker.service", "/etc/systemd/system/linnex-worker.service"),
        (root / "deploy/sandbox/linnex-worker.socket", "/etc/systemd/system/linnex-worker.socket"),
        (root / "deploy/sandbox/capacity.toml", "/etc/linnex/capacity.toml"),
    ):
        expected = hashlib.sha256(path.read_bytes()).hexdigest()
        entries = [line for line in checksums if line.endswith(f"  {destination}")]
        if entries != [f"{expected}  {destination}"]:
            errors.append(f"unverified node file: {path}")
    return errors


def _application(root: Path) -> list[str]:
    errors: list[str] = []
    sandbox = root / "apps/sandbox"
    contract = ast.parse((root / "core/capabilities/models.py").read_text())
    requests = [node for node in contract.body if isinstance(node, ast.ClassDef) and node.name == "CodeExecutionRequest"]
    fields = {stmt.target.id for cls in requests for stmt in cls.body
              if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)}
    if len(requests) != 1 or fields != {"model_config", "program_id", "env", "context", "args", "state", "metadata", "timeout_seconds", "debug"}:
        errors.append("Execution requires a published program and invocation data only")
    debug = ast.parse((root / "core/capabilities/debug.py").read_text())
    sessions = [node for node in debug.body if isinstance(node, ast.ClassDef) and node.name == "DebugSession"]
    options = {stmt.target.id for cls in sessions for stmt in cls.body
               if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)}
    exception_flags = [
        stmt for cls in sessions for stmt in cls.body if isinstance(stmt, ast.AnnAssign)
        and isinstance(stmt.target, ast.Name) and stmt.target.id == "break_on_exception"
    ]
    if (len(sessions) != 1 or options != {"session_id", "breakpoints", "break_on_exception"}
            or len(exception_flags) != 1 or ast.unparse(exception_flags[0].annotation) != "bool"
            or not isinstance(exception_flags[0].value, ast.Constant) or exception_flags[0].value.value is not False):
        errors.append("Debug accepts only a session identifier, line numbers and an opt-in exception flag")
    runner = ast.parse((root / "apps/flows/src/runners/remote.py").read_text())
    executions = [
        method for cls in runner.body if isinstance(cls, ast.ClassDef) and cls.name == "RemoteSandboxRunner"
        for method in cls.body if isinstance(method, ast.AsyncFunctionDef) and method.name == "execute"
    ]
    if len(executions) != 1:
        errors.append("Flows requires a single Sandbox executor")
    else:
        execute = executions[0]
        parameters = {arg.arg for arg in [*execute.args.args, *execute.args.kwonlyargs]}
        calls = {node.func.attr for node in ast.walk(execute)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
        # Only the scoped manifest may consume tool bindings. The remote request
        # must still carry a signed handle, never executable code or the manifest.
        references = [n for n in ast.walk(execute) if isinstance(n, ast.Name) and n.id == "bindings"]
        scopes = [
            item.context_expr for block in ast.walk(execute) if isinstance(block, ast.AsyncWith)
            for item in block.items if isinstance(item.context_expr, ast.Call)
            and isinstance(item.context_expr.func, ast.Name) and item.context_expr.func.id == "program_scope"
        ]
        if (len(references) != 1 or len(scopes) != 1 or len(scopes[0].args) != 4
                or scopes[0].args[2] is not references[0]):
            errors.append("Flows bindings must stay in the local signed program scope")
        if parameters != {"self", "program_id", "args", "state", "language", "bindings"} or calls.intersection(
            {"validate", "bind", "_publish", "_submit", "_source", "prepare"}
        ):
            errors.append("Flows execution must consume a program_id without publication")
    for path in sandbox.rglob("*.py"):
        if not {"target", "node_modules"}.intersection(path.parts):
            errors.append(f"{path}: Sandbox service must be Rust")
    for unit in ("src/main.rs", "src/server.rs", "controller/src/main.rs", "guest/src/main.rs"):
        if not (sandbox / unit).is_file():
            errors.append(f"Sandbox requires {unit}")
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
    if "/opt/sandbox" not in env or "/run/linnex/operator/worker.sock" not in env:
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
    if "/opt/sandbox/sandbox-python-site" not in dockerfile or "/opt/sandbox/sandbox-node-modules" not in dockerfile:
        errors.append("Dockerfile: sandbox-зависимости Python и Node не предсобраны")
    return errors


def _process_boundary(root: Path) -> list[str]:
    errors: list[str] = []
    for path in (root / "apps/sandbox/src").glob("*.rs"):
        text = path.read_text()
        if "Command::new(" in text and (path.name != "editor.rs" or ".env_clear()" not in text):
            errors.append(f"{path}: service subprocess outside isolated editor")
    return errors


def _libraries(root: Path) -> list[str]:
    errors: list[str] = []
    libraries = json.loads((root / "core/capabilities/sandbox_libraries.json").read_text())
    allowed = set(libraries["PYTHON_ALLOWED_IMPORT_ROOTS"])
    node_allowed = set(libraries["NODE_ALLOWED_PACKAGES"])
    requirements = (
        root / "apps/sandbox/sdk/requirements.txt"
    ).read_text(encoding="utf-8")
    for line in requirements.splitlines():
        name = re.split(r"[<>=\s]", line.strip(), maxsplit=1)[0]
        if not name or name.startswith("#"):
            continue
        import_name = _REQUIREMENT_IMPORTS.get(name)
        if import_name is None:
            errors.append(f"sdk/requirements.txt: нет соответствия import для {name}")
            continue
        if import_name not in allowed:
            errors.append(
                f"sdk/requirements.txt: {name} ({import_name}) отсутствует в PYTHON_ALLOWED_IMPORT_ROOTS"
            )
    package_text = (
        root / "apps/sandbox/sdk/package.json"
    ).read_text(encoding="utf-8")
    dependencies_match = re.search(r'"dependencies"\s*:\s*\{([^}]*)\}', package_text)
    if dependencies_match is None:
        return [*errors, "sdk/package.json: нет dependencies"]
    dependency_names: list[str] = []
    for match in re.finditer(r'"([^"]+)"\s*:', dependencies_match.group(1)):
        dependency_names.append(match.group(1))
    for name in dependency_names:
        if name in _NODE_TOOLCHAIN_PACKAGES:
            continue
        if name not in node_allowed:
            errors.append(f"sdk/package.json: {name} отсутствует в NODE_ALLOWED_PACKAGES")
    for name in ("zod", "cheerio", "yaml", "lodash"):
        if name not in dependency_names or name not in node_allowed:
            errors.append(f"node sandbox: пакет {name} должен быть и в package.json, и в allowlist")
    return errors


def main() -> int:
    return report("sandbox_exec_isolation", collect_errors())


if __name__ == "__main__":
    raise SystemExit(main())
