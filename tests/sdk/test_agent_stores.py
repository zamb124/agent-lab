"""Exercise the release CLI and a real, isolated bare Git marketplace."""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import cast
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest

from core.capabilities.catalog import read_kits
from core.capabilities.reviews import review_definitions
from deploy.scripts import agent_stores as stores
from deploy.scripts.mcp_metrics import Baseline, report

_EXPECTED = Baseline("expected", 33, 20)


def _reading(second: int = 0, *, host: str = "linnex.io", result: str = "ok", elapsed: int = 400) -> str:
    return json.dumps({
        "utc": f"2026-12-27T23:{second // 60:02}:{second % 60:02}Z",
        "host": host, "catalogSha256": "expected", "result": result,
        "requests": {
            name: {"status": code, "ms": elapsed if name == "tools/list" else 100}
            for name, code in (
                ("/.well-known/oauth-protected-resource/mcp", 200),
                ("/.well-known/oauth-protected-resource", 200), ("/.well-known/oauth-authorization-server", 200),
                ("/.well-known/ai-catalog.json", 200), ("/mcp/server-card", 200),
                ("initialize", 200), ("OPTIONS", 204), ("tools/list", 200),
                ("prompts/list", 200), ("tools/call", 401), ("prompts/get", 401),
                ("2026-07-28 server/discover", 200), ("2026-07-28 tools/list", 200), ("2026-07-28 prompts/list", 200),
                ("2026-07-28 tools/call", 401), ("2026-07-28 prompts/get", 401),
            )
        },
        "tools": 33, "prompts": 20,
    })


def _window(tmp_path: Path, *rows: str) -> dict[str, dict[str, object]]:
    log = tmp_path / "audit.jsonl"
    _ = log.write_text("\n".join(rows), encoding="utf-8")
    return report(
        log, hosts=stores.audit_hosts("system"), start="2026-12-27T23:00:00Z",
        end="2026-12-27T23:20:00Z", baseline=_EXPECTED,
    )


def test_audit_window_counts_first_attempt_and_gaps(tmp_path: Path) -> None:
    data = _window(
        tmp_path, _reading(310), _reading(3, result="TimeoutError"), _reading(12),
        _reading(300, elapsed=481), _reading(600, elapsed=703), _reading(1200),
    )
    assert data["linnex.io"] == {
        "planned": 4, "observed": 3, "successful": 2, "missing": 1, "retries": 2,
        "failureCounts": {"timeout": 1}, "coveragePct": 75.0, "availabilityPct": 50.0,
        "toolsListMs": {"p95": 703, "p99": 703}, "statelessToolsListMs": {"p95": 100, "p99": 100},
    }
    assert data["system.linnex.io"]["missing"] == 4
    assert data["system.linnex.io"]["toolsListMs"] == {"p95": None, "p99": None}


def test_audit_separates_hosts_and_release_evidence(tmp_path: Path) -> None:
    data = _window(
        tmp_path, _reading(), _reading(0, host="system.linnex.io", result="SSLError"),
        _reading(300).replace("expected", "old"), _reading(600, elapsed=5501),
        _reading(900, result="internal details omitted"),
    )
    assert data["linnex.io"]["failureCounts"] == {"wrong_baseline": 1, "timeout": 1, "contract": 1}
    assert data["system.linnex.io"]["failureCounts"] == {"tls": 1}
    assert "internal details" not in json.dumps(data)


@pytest.mark.parametrize("invalid", [
    "not-json", _reading(host="other.linnex.io"), _reading().replace('"status": 401', '"status": 200'),
    _reading().replace("2026-07-28 tools/call", "other"), _reading().replace("server/discover", "missing"),
    _reading().replace("/mcp/server-card", "/missing"), _reading().replace("oauth-authorization-server", "other"),
    _reading().replace('"ms": 400', '"ms": false'), _reading().replace('"prompts/list"', '"wrong"'),
])
def test_audit_does_not_count_broken_proof(tmp_path: Path, invalid: str) -> None:
    with pytest.raises(ValueError, match="line 1"):
        _ = _window(tmp_path, invalid)


def test_audit_compares_counts_against_release(tmp_path: Path) -> None:
    data = _window(tmp_path, _reading().replace('"tools": 33', '"tools": 32'), _reading(300).replace('"prompts": 20', '"prompts": 1'))
    assert data["linnex.io"]["failureCounts"] == {"contract": 2}
    assert data["linnex.io"]["successful"] == 0


def test_audit_disallows_partial_slots(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="five-minute"):
        _ = report(
            tmp_path, hosts=stores.audit_hosts(""), start="2026-12-27T23:00:01Z",
            end="2026-12-27T23:20:00Z", baseline=_EXPECTED,
        )


def test_audit_percentile_uses_nearest_rank(tmp_path: Path) -> None:
    log = tmp_path / "audit.jsonl"
    _ = log.write_text("\n".join(
        _reading(elapsed=(slot + 1) * 10).replace("23:00:00", f"{slot // 12:02}:{(slot % 12) * 5:02}:00")
        for slot in range(100)
    ), encoding="utf-8")
    checks = report(
        log, hosts=stores.audit_hosts(""), start="2026-12-27T00:00:00Z",
        end="2026-12-27T08:20:00Z", baseline=_EXPECTED,
    )
    assert checks["linnex.io"]["toolsListMs"] == {"p95": 950, "p99": 990}
    assert checks["linnex.io"]["availabilityPct"] == 100.0


def test_audit_rejects_late_success() -> None:
    audit = stores.EndpointAudit()
    with pytest.raises(SystemExit, match="tools/list exceeded 5.5s"):
        audit.record("tools/list", 5.501, 200)
    assert audit.observations["tools/list"]["status"] == 200
    assert audit.observations["tools/list"]["ms"] == 5501


def test_store_release(tmp_path: Path) -> None:
    root = tmp_path / "source"
    for src in (
        stores.LOCK,
        Path(stores.__file__),
        stores.ROOT / "LICENSE",
        *sorted((stores.ROOT / "deploy/agent-skills").glob("*/SKILL.md")),
        stores.ROOT / "desktop/src-tauri/icons/icon.png",
        stores.ROOT / "core/identity/mcp_clients.json",
        stores.ROOT / "core/identity/mcp_server.json",
        stores.ROOT / "deploy/helm/agent-lab/values-prod.yaml",
    ):
        dst = root / src.relative_to(stores.ROOT)
        dst.parent.mkdir(parents=True, exist_ok=True)
        _ = shutil.copyfile(src, dst)

    def run(*args: str, ok: bool = True) -> str:
        result = subprocess.run(
            args,
            cwd=root,
            env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)},
            text=True,
            capture_output=True,
            timeout=30,
        )
        assert (result.returncode == 0) is ok, result.stderr
        return result.stdout if ok else result.stderr

    script = (sys.executable, "deploy/scripts/agent_stores.py")
    _ = run(*script, "check")
    assert "single company" in run(*script, "audit", "--company", "outside.example", ok=False)
    initial = run(*script, "release")
    assert "MCP Registry disabled" in initial and "Git marketplace disabled" in initial
    (first,) = (root / ".cache/agent-stores").iterdir()
    assert run(*script, "release") == initial
    readme = (first / "marketplace/README.md").read_text()
    for name, install in (
        ("Cursor", "https://cursor.com/install-mcp"),
        ("Kiro", "https://kiro.dev/launch/mcp/add"),
    ):
        (query,) = re.findall(rf"\[{name}\]\({re.escape(install)}\?([^)]+)\)", readme)
        parameters = parse_qs(query)
        assert set(parameters) == {"name", "config"}
        assert parameters["name"] == ["linnex"]
        (encoded,) = parameters["config"]
        payload = base64.b64decode(encoded, validate=True) if name == "Cursor" else encoded
        suffix = "?connect=1" if name == "Cursor" else ""
        assert json.loads(payload) == {"url": stores.RESOURCE + suffix}
    links = re.findall(r"\((https://vscode\.dev/redirect\?[^)]+)\)", readme)
    assert len(links) == 2
    for scheme, link in zip(("vscode", "vscode-insiders"), links, strict=True):
        (target,) = parse_qs(urlsplit(link).query)["url"]
        parsed = urlsplit(target)
        assert (parsed.scheme, parsed.netloc, parsed.path) == (scheme, "chat-plugin", "/install")
        assert parse_qs(parsed.query) == {"source": ["zamb124/linnex-plugins"], "plugin": ["linnex"]}
    for client in ("codex", "claude", "copilot"):
        assert f"{client} plugin marketplace add" in readme
    assert f"gemini extensions install {stores.REPOSITORY}" in readme
    manifest = cast(dict[str, object], json.loads((first / "marketplace/server.json").read_bytes()))
    assert manifest["name"] == stores.CLIENTS["registry_name"] == "io.linnex/linnex"
    assert manifest["remotes"] == [{"type": "streamable-http", "url": stores.RESOURCE}]
    gemini = cast(
        dict[str, object], json.loads((first / "marketplace/gemini-extension.json").read_bytes())
    )
    assert gemini["mcpServers"] == {"linnex": {"type": "http", "url": stores.RESOURCE}}
    skills = {
        path.relative_to(stores.ROOT / "deploy/agent-skills"): path.read_bytes()
        for path in (stores.ROOT / "deploy/agent-skills").glob("*/SKILL.md")
    }
    expected: set[Path] = set()
    for name, kit in read_kits().items():
        relative = Path("linnex-" + name.replace("_", "-")) / "SKILL.md"
        assert f"(https://linnex.io/documentation/mcp-prompts/#{name})" in readme
        expected.add(relative)
        assert f"(plugins/portable/skills/{relative.as_posix()})" in stores.README
        content = skills[relative]
        for method in kit:
            assert f"`{method.require_tool_id()}`".encode() in content
        assert b"`action_status`" not in content
        for action in review_definitions():
            assert f"`{action.require_tool_id()}`".encode() not in content
    for action in review_definitions():
        target = action.require_tool_id()
        relative = Path("linnex-propose-" + target.replace("_", "-")) / "SKILL.md"
        expected.add(relative)
        source = skills[relative].decode()
        assert f"`{target}`" in source
        assert f"(plugins/portable/skills/{relative.as_posix()})" in readme
        assert f"| `{target}` |" in readme
        required = action.input_schema["required"]
        assert isinstance(required, list) and required
        for key in required:
            assert f"`{key}`" in source
    assert set(skills) == expected
    with zipfile.ZipFile(first / "gitverse.zip") as cards:
        assert len(cards.namelist()) == 3 and "icons/linnex.png" in cards.namelist()
        for locale, prefix in (("ru", ""), ("en", "en/")):
            card = json.loads(cards.read(f"productivity/properties/{locale}/linnex.json"))
            assert card["docs_url"] == f"https://linnex.io/documentation/{prefix}mcp/"
    for channel in ("portable", "claude", "cursor"):
        with zipfile.ZipFile(first / (channel + ".zip")) as archive:
            path = ".mcp.json" if channel == "claude" else "mcp.json"
            config = cast(dict[str, dict[str, dict[str, object]]], json.loads(archive.read(path)))
            server = config["mcpServers"]["linnex"]
            assert b"https://linnex.io" in archive.read("README.md")
            for relative, content in skills.items():
                entry = "skills/" + relative.as_posix()
                built = archive.read(entry)
                if relative.parts[0].startswith("linnex-propose-"):
                    assert built.startswith(content.rstrip() + b"\n\n")
                    for key in ("review_url", "pending_action_id", "action_status", "pending_approval", "applied"):
                        assert built.count(f"`{key}`".encode()) == 1
                else:
                    assert built == content
                assert entry.encode() in archive.read("README.md")
            if channel == "portable":
                assert server["type"] == "streamable-http"
                assert "plugin.json" in archive.namelist()
                assert ".mcp.json" not in archive.namelist()
            assert server["url"] == stores.RESOURCE + ("?connect=1" if channel == "cursor" else "")
            assert server.keys() <= {"type", "url", "extensions"}
            assert all(
                archive.read(f) == (first / "marketplace/plugins" / channel / f).read_bytes()
                for f in archive.namelist()
            )

    with zipfile.ZipFile(first / "openai.zip") as upload:
        with zipfile.ZipFile(first / "portable.zip") as portable:
            assert set(upload.namelist()) == set(portable.namelist())
            assert [
                name for name in upload.namelist() if upload.read(name) != portable.read(name)
            ] == ["mcp.json"]
            assert b"registrationUrl" in upload.read("mcp.json")
            assert b"extensions" not in portable.read("mcp.json")
    repo = tmp_path / "plugins.git"
    _ = run("git", "init", "--bare", "-b", "main", str(repo))
    with pytest.raises(SystemExit, match="has not received"):
        stores.sync_marketplace(first / "marketplace", str(repo), publish=False)
    assert not run("git", "-C", str(repo), "for-each-ref").strip()
    stores.sync_marketplace(first / "marketplace", str(repo), publish=True)
    stores.sync_marketplace(first / "marketplace", str(repo), publish=False)
    stores.sync_marketplace(first / "marketplace", str(repo), publish=True)
    history = ("git", "-C", str(repo), "rev-list", "--count", "main")
    assert run(*history).strip() == "1"
    tags = ("git", "-C", str(repo), "tag", "--list")
    first_tag = run(*tags).strip()
    assert first_tag == f"v1.0.{stores.versions(False)['portable']['patch']}"
    # Packaging-only edit. It must never trigger a registry version bump.
    with (root / "LICENSE").open("a") as license_file:
        _ = license_file.write("\n")
    assert "agent-stores-update" in run(*script, "check", ok=False)
    _ = run(*script, "update")
    (second,) = set(first.parent.iterdir()) - {first}
    assert (second / "marketplace/server.json").read_bytes() == (
        first / "marketplace/server.json"
    ).read_bytes()
    with pytest.raises(SystemExit, match="has not received"):
        stores.sync_marketplace(second / "marketplace", str(repo), publish=False)
    assert run(*history).strip() == "1"
    stores.sync_marketplace(second / "marketplace", str(repo), publish=True)
    stores.sync_marketplace(second / "marketplace", str(repo), publish=False)
    assert run(*history).strip() == "2"
    assert first_tag in run(*tags).splitlines()
    assert len(run(*tags).splitlines()) == 2
    with pytest.raises(SystemExit, match="stale release"):
        stores.sync_marketplace(first / "marketplace", str(repo), publish=True)
    assert run(*history).strip() == "2"
    latest, = set(run(*tags).splitlines()) - {first_tag}
    _ = run("git", "-C", str(repo), "tag", "-f", latest, first_tag)
    for publish in (False, True):
        with pytest.raises(SystemExit, match="tag has different contents"):
            stores.sync_marketplace(second / "marketplace", str(repo), publish=publish)
    _ = run("git", "-C", str(repo), "tag", "-f", latest, "main")
    _ = (second / "marketplace/.env").write_text("unexpected")
    assert "Modified local" in run(*script, "release", ok=False)
    with pytest.raises(SystemExit, match="same versions"):
        stores.sync_marketplace(second / "marketplace", str(repo), publish=True)
    assert run(*history).strip() == "2"


@pytest.mark.asyncio
async def test_registry_proof(frontend_client: httpx2.AsyncClient) -> None:
    from core.platform_brand import resolve_brand

    path = "/.well-known/mcp-registry-auth"
    record = resolve_brand(stores.HOST).mcp_registry_auth
    assert record
    proof = await frontend_client.get(stores.ORIGIN + path, follow_redirects=False)
    assert proof.status_code == 200
    assert proof.headers["content-type"].startswith("text/plain")
    assert proof.text == f"{record}\n"
    prefix = "v=MCPv1; k=ed25519; p="
    assert record.startswith(prefix)
    assert len(base64.b64decode(record.removeprefix(prefix), validate=True)) == 32
    other = await frontend_client.get(
        f"https://company.{stores.HOST}{path}", follow_redirects=False
    )
    assert other.status_code == 404
