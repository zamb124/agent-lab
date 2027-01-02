"""Rust dependencies stay independent from the free-threaded Python adapter."""

import ast
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from linnex_native import router_scope_digest, router_selection_digest, router_turn_key

from scripts.gates.backend.billing_span import router_journal_errors
from scripts.gates.backend.http_transport import violations

ROOT = Path(__file__).resolve().parents[2]


def _dependencies(workspace: str, *packages: str) -> set[str]:
    result = subprocess.run(
        ["cargo", "tree", "--locked", "--edges", "normal,build", "--prefix", "none", "--format", "{p}",
         *(part for package in packages for part in ("--package", package))],
        cwd=ROOT / workspace, capture_output=True, check=True, text=True, timeout=90,
    )
    return {row.removesuffix(" (*)") for row in result.stdout.splitlines() if row}


def test_router_links_the_same_pure_crates_without_a_python_runtime() -> None:
    core = _dependencies("core", "linnex-billing-core", "linnex-http-core", "linnex-capabilities")
    adapter = _dependencies("core", "linnex-native")
    router = _dependencies("apps/router")
    assert core and core <= adapter
    assert {row for row in core if row.startswith(("linnex-", "url ", "bigdecimal "))} <= router
    assert any(row.startswith("pyo3 ") for row in adapter)
    assert any(row.startswith("linnex-authz ") for row in adapter & router)
    assert any(row.startswith("linnex-http-transport ") for row in adapter & router)
    assert not any(row.startswith(("linnex-native ", "pyo3", "cpython ", "python3-sys ")) for row in router | core)
    assert not any(row.startswith(("reqwest ", "tokio ", "hyper ", "sqlx", "redis ")) for row in core)


def test_billing_gate_rejects_an_independent_journal_formula() -> None:
    for path, name in (
        ("core/billing/router.py", "router_scope_digest"),
        ("core/billing/router.py", "router_settlement"),
        ("core/ai/router_access.py", "router_selection_digest"),
        ("core/ai/router_flow.py", "router_turn_key"),
        ("core/ai/router_publication.py", "router_publication_aad"),
        ("core/ai/router_publication.py", "router_readiness_aad"),
    ):
        code = (ROOT / path).read_text()
        assert not router_journal_errors(path, ast.parse(code))
        assert router_journal_errors(path, ast.parse(code.replace(name + "(", "compute_locally(")))


def test_native_admission_preserves_existing_journal_keys() -> None:
    def persisted(values: object) -> str:
        return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()

    scope = ("магазин", "проект🛒", "key", "retry")
    assert router_scope_digest(*scope, 0) == persisted(scope)
    assert router_scope_digest(*scope, 2) == persisted([*scope, "model:2"])
    assert router_scope_digest("другая", *scope[1:], 0) != persisted(scope)
    terms = [("группа\x7f", "a" * 64, "None", "0.00100"), ('модель"\\\n', "b" * 64, "None", "2")]
    assert router_selection_digest(terms) == persisted(terms)
    assert router_selection_digest(terms[::-1]) != persisted(terms)

    for purpose in ("summary", "chat", "reflection", "image"):
        index = 2 if purpose == "image" else 0
        claims = {
            "audience": "router.flows", "flow_id": "агент", "session_id": "агент:☎", "context_id": "☎",
            "request_id": "сообщение", "task_id": "📎", "durable_execution_branch_id": "главная",
            "source_node_id": "узел", "durable_node_schedule_sequence": 4, "turn": 1, "purpose": purpose,
            "route": {"image_index": index},
        }
        key = persisted(["flows-v1", "агент", "агент:☎", "📎", "главная", "узел", 4, purpose, 1,
                         "сообщение" if purpose == "summary" else None, 2])
        assert router_turn_key(json.dumps(claims), 2) == (
            "flows:агент", persisted([key, "image", index]) if index else key,
        )
    principal = "execution:" + persisted(["владелец", "пространство", "🎯"])
    proxy = {
        "audience": "router.proxy", "user_id": "владелец", "request_digest": "b" * 64, "route": {"image_index": 0},
        "scope": {"kind": "execution", "namespace": "пространство", "resource_id": "🎯"},
    }
    assert router_turn_key(json.dumps(proxy), 0) == (principal, persisted(["proxy-v1", principal, "b" * 64, 0]))


def test_http_transport_gate_detects_independent_connectors(tmp_path: Path) -> None:
    assert violations(ROOT) == []
    client = tmp_path / "core/http/client.py"
    client.parent.mkdir(parents=True)
    _ = client.write_text((ROOT / "core/http/client.py").read_text().replace("RoutePlan(", "PrivatePlan("))
    for directory in ("apps/router/src", "core/native/python/src", "core/authz/native/src"):
        path = tmp_path / directory / "duplicate.rs"
        path.parent.mkdir(parents=True)
        _ = path.write_text("fn make() { let _ = reqwest::Client::builder(); }")
    findings = violations(tmp_path)
    assert len(findings) == 4
    assert any("linnex_native.RoutePlan" in finding for finding in findings)
    assert sum("duplicate.rs" in finding for finding in findings) == 3


def test_native_extension_keeps_the_gil_disabled_and_requests_isolated() -> None:
    # A previous import or PYTHON_GIL=0 can conceal an incompatible extension.
    env = os.environ.copy()
    _ = env.pop("PYTHON_GIL", None)
    _ = subprocess.run(
        [sys.executable, "-I", "-W", "error", "-c", """
import sys
from concurrent.futures import ThreadPoolExecutor

assert not sys._is_gil_enabled()
import linnex_native as native

def invoke(i):
    read = i % 2
    cost, lines = native.quote_tokens(1, 0, (read, 0, None, None, None, None),
        (str(i), '1', '0', '1', None, None, None, None))
    assert int(cost) == (0 if read else i)
    assert lines[0][0] == ('read' if read else 'input')
    fast = (1.0, 0.1, 0, 0.0)
    cold = [None, None]
    cold[read] = fast
    assert native.rank_routes(cold, 1, 2, 300) == ([1 - read, read], 6)
    assert native.normalized_http_origin(f'https://tenant{i}.example/api') == f'https://tenant{i}.example:443'

with ThreadPoolExecutor(8) as pool:
    list(pool.map(invoke, range(1, 2001)))
assert not sys._is_gil_enabled()
"""],
        check=True, env=env, timeout=30,
    )


def test_signed_request_fingerprints_match_original_wire_contract() -> None:
    from linnex_native import inference_digest, turn_body_digest

    body = '{"model":"звук"}'.encode()
    assert turn_body_digest(body) == "e4ff0128d41cf0c0a5e498b030f8758871ae228b7efe434c0599344676245b19"
    assert inference_digest("application/json", body) == "9cabc70ab26ae24e625c8e2b14454542f4018f0bebdbf9c04179815b9e16ab1a"
    assert turn_body_digest(b"") == "249021c9fab130f55aea75963f2cb400a9b0e57857848cfdf8b057995f795e90"
    audio = bytes([97, 0, 255])
    assert inference_digest("application/json", audio) == "79b845a1ba5e4ae04192b82d1f37d4a3764f3b37a142a819248d0396d2fa5fd3"


def test_publication_matches_persisted_v1_context() -> None:
    from linnex_native import router_publication_aad, router_readiness_aad

    release = "сборка-🛒"
    binding = {
        "company": "компания", "project": "team/1", "principal": 'id"42', "release": release,
        "model": "model\n1", "method": "chat/completions", "target": "one,two", "revision": "1\\2",
    }
    # The v1 publisher wrote compact UTF-8 JSON. Preserve delimiters, escaping and field order.
    expected = json.dumps(["router-publication-v1", *binding.values()], ensure_ascii=False, separators=(",", ":"))
    assert router_publication_aad(**binding) == expected.encode()
    assert router_readiness_aad(release) == '["router-readiness-v1","сборка-🛒"]'.encode()
    for field in binding:
        assert router_publication_aad(**{**binding, field: ""}) != expected.encode()
