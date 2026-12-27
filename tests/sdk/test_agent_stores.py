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
from deploy.scripts import agent_stores as stores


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
        # Comparing a contract uses the optional Memory step in the same skill.
        skill = "contract_evidence" if name == "contract_compare" else name
        relative = Path("linnex-" + skill.replace("_", "-")) / "SKILL.md"
        expected.add(relative)
        assert f"(plugins/portable/skills/{relative.as_posix()})" in stores.README
        content = skills[relative]
        for method in kit:
            assert f"`{method.require_tool_id()}`".encode() in content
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
                assert archive.read(entry) == content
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
