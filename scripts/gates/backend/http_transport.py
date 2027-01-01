"""Both executors use the shared HTTP connection and replay policy."""

import ast
import re
from pathlib import Path

_CONNECTOR = re.compile(
    r"\bfn (?:time_connection|send_upstream|connect_failed_before_send)\b"
    + r"|\bClient\s*::\s*(?:builder|new)\s*\(",
)


def violations(root: Path) -> list[str]:
    errors: list[str] = []
    client = root / "core/http/client.py"
    tree = ast.parse(client.read_text())
    imports = {(node.module, alias.name) for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
               for alias in node.names}
    calls = {node.func.id for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    for module, name in (("linnex_native", "RoutePlan"), ("core.http.native_transport", "NativeTransport")):
        if (module, name) not in imports or name not in calls:
            errors.append(f"{client} must use {module}.{name}")
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in {
            "_route_errors", "_request_via_proxy_rotation", "_request_direct_burst", "_retry_http_statuses_for_smart",
        }:
            errors.append(f"{client}:{node.lineno} move {node.name} to the native route plan")
    for folder, consumer in (
        ("apps/router/src", "transport.rs"),
        ("core/native/python/src", "http.rs"),
        ("core/authz/native/src", "lib.rs"),
    ):
        for path in (root / folder).rglob("*.rs"):
            code = re.split(r"#\[cfg\(test\)\]\s+mod tests\s*\{", path.read_text(), maxsplit=1)[0]
            if path.name == consumer and ("linnex_http_transport::" not in code or "client_builder(" not in code):
                errors.append(f"{path} missing the shared HTTP client builder")
            for match in _CONNECTOR.finditer(code):
                number = code.count("\n", 0, match.start()) + 1
                errors.append(f"{path}:{number} use the connector in core/http/transport")
    return errors


if __name__ == "__main__":
    findings = violations(Path.cwd())
    for finding in findings:
        print(finding)
    raise SystemExit(int(bool(findings)))
