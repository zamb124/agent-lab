"""Build public Linnex adapters from the release tree. No runtime dependencies."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from http.client import HTTPSConnection
from pathlib import Path
from typing import TypedDict, cast


class PublicPaths(TypedDict):
    resource_path: str
    oauth_path: str


class Version(TypedDict):
    patch: int
    sha256: str


ROOT = Path(__file__).resolve().parents[2]


class Options(argparse.Namespace):
    action: str = "build"
    output: Path = ROOT / ".cache/agent-stores"


LOCK = ROOT / "deploy/agent-stores.json"
CLIENTS = cast(PublicPaths, json.loads((ROOT / "core/identity/mcp_clients.json").read_bytes()))
HOST = "linnex.io"
ORIGIN = f"https://{HOST}"
RESOURCE = ORIGIN + CLIENTS["resource_path"]
OAUTH = ORIGIN + CLIENTS["oauth_path"]
DESCRIPTION = "Search your Linnex workspace, draft replies and review changes before they run."
NAME = "linnex"
MARKET = "linnex-plugins"
OWNER = {"name": "Linnex"}
CHANNELS = ("codex", "claude", "cursor", "gemini", "registry")
README = f"""# Linnex

{DESCRIPTION}

Install one Linnex integration per client. Sign in to {ORIGIN}, check the company
and select the actions to allow. Ask the agent to use `linnex_help` to discover
available operations. Review proposals in Linnex before approving changes.

Manage access at {OAUTH}/connections. For a different deployment, open that
workspace's connection page and install its own remote MCP URL instead.

[Support]({ORIGIN}/support) · [Privacy]({ORIGIN}/policy) · [Terms]({ORIGIN}/terms)
"""


def encoded(data: object) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def files(channel: str, version: str) -> dict[str, bytes]:
    http: dict[str, object] = {"type": "http", "url": RESOURCE}
    if channel == "gemini":
        return {
            "gemini-extension.json": encoded(
                {
                    "name": NAME,
                    "version": version,
                    "description": DESCRIPTION,
                    "mcpServers": {NAME: http},
                }
            )
        }
    if channel == "registry":
        return {
            "server.json": encoded(
                {
                    "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
                    "name": "io.linnex/linnex",
                    "title": "Linnex",
                    "description": DESCRIPTION,
                    "version": version,
                    "websiteUrl": ORIGIN,
                    "remotes": [{"type": "streamable-http", "url": RESOURCE}],
                }
            )
        }
    folder = f"plugins/{channel}"
    manifest: dict[str, object] = {
        "name": NAME,
        "author": OWNER,
        "description": DESCRIPTION,
        "version": version,
        "homepage": ORIGIN,
        "license": "Elastic-2.0",
        "keywords": ["workspace", "productivity", "mcp"],
    }
    plugin = {"name": NAME, "description": DESCRIPTION, "source": f"./{folder}"}
    market = {
        "name": MARKET,
        "owner": OWNER,
        "metadata": {"description": DESCRIPTION},
        "plugins": [plugin],
    }
    market_path = f".{channel}-plugin/marketplace.json"
    server: dict[str, object] = {"url": RESOURCE}
    mcp_file = ".mcp.json"
    assets = {f"{folder}/assets/icon.png": (ROOT / "desktop/src-tauri/icons/icon.png").read_bytes()}
    if channel == "codex":
        market_path = ".agents/plugins/marketplace.json"
        market = {
            "name": MARKET,
            "interface": {"displayName": "Linnex"},
            "plugins": [
                {
                    "name": NAME,
                    "source": {"source": "local", "path": f"./{folder}"},
                    "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                    "category": "Productivity",
                }
            ],
        }
        manifest.update(
            {
                "mcpServers": "./.mcp.json",
                "interface": {
                    "displayName": "Linnex",
                    "shortDescription": "Work with your Linnex team",
                    "longDescription": DESCRIPTION,
                    "developerName": "Linnex",
                    "category": "Productivity",
                    "websiteURL": ORIGIN,
                    "privacyPolicyURL": ORIGIN + "/policy",
                    "termsOfServiceURL": ORIGIN + "/terms",
                    "supportURL": ORIGIN + "/support",
                    "composerIcon": "./assets/icon.png",
                    "logo": "./assets/icon.png",
                    "defaultPrompt": ["What can I do in my Linnex workspace?"],
                },
            }
        )
        server["extensions"] = {
            "com.openai": {
                "auth": {
                    "type": "oauth",
                    "client": {"mode": "dcr"},
                    "authorizationUrl": OAUTH + "/authorize",
                    "registrationUrl": OAUTH + "/register",
                    "tokenUrl": OAUTH + "/token",
                }
            }
        }
    elif channel == "cursor":
        manifest["displayName"] = "Linnex"
        manifest["logo"] = "assets/icon.png"
        mcp_file = "mcp.json"
    elif channel == "claude":
        manifest["privacyPolicyUrl"] = ORIGIN + "/policy"
        server = http
    else:
        raise ValueError(channel)
    return {
        **assets,
        market_path: encoded(market),
        f"{folder}/.{channel}-plugin/plugin.json": encoded(manifest),
        f"{folder}/{mcp_file}": encoded({"mcpServers": {NAME: server}}),
        f"{folder}/README.md": README.encode(),
        f"{folder}/LICENSE": (ROOT / "LICENSE").read_bytes(),
    }


def fingerprint(payload: dict[str, bytes]) -> str:
    return hashlib.sha256(
        encoded({name: hashlib.sha256(content).hexdigest() for name, content in payload.items()})
    ).hexdigest()


def read_lock(data: str | bytes) -> dict[str, Version]:
    lock = cast(dict[str, Version], json.loads(data))
    for item in lock.values():
        if (
            type(item["patch"]) is not int
            or item["patch"] < 0
            or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
        ):
            raise SystemExit("Invalid agent package version")
    return lock


def versions(update: bool) -> dict[str, Version]:
    if not re.search(
        rf"(?m)^publicBaseHost: {re.escape(HOST)}$",
        (ROOT / "deploy/helm/agent-lab/values-prod.yaml").read_text(),
    ):
        raise SystemExit("Public host differs from the production chart")
    for path in (CLIENTS["resource_path"], CLIENTS["oauth_path"]):
        if not re.fullmatch(r"(?:/[a-z0-9-]+)+", path):
            raise SystemExit("Invalid public MCP path")
    lock = read_lock(LOCK.read_bytes()) if LOCK.exists() else {}
    result: dict[str, Version] = {}
    for channel in CHANNELS:
        previous = lock.get(channel)
        digest = fingerprint(files(channel, "0.0.0"))
        patch = previous["patch"] if previous else 0
        if previous and previous["sha256"] != digest:
            patch += 1
        result[channel] = {"patch": patch, "sha256": digest}
    if result != lock:
        if not update:
            raise SystemExit(
                "Agent packages changed. Run make agent-stores-update and commit deploy/agent-stores.json"
            )
        _ = LOCK.write_bytes(encoded(result))
    return result


def build(output: Path, lock: dict[str, Version]) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    destination = output / hashlib.sha256(encoded(lock)).hexdigest()
    with tempfile.TemporaryDirectory(dir=output) as work:
        stage = Path(work) / "release"
        (stage / "marketplace").mkdir(parents=True)
        for channel, entry in lock.items():
            version = f"1.0.{entry['patch']}"
            print(channel, version, entry["sha256"][:12])
            payload = files(channel, version)
            if channel == "registry":
                _ = (stage / "server.json").write_bytes(payload["server.json"])
                continue
            if channel == "gemini":
                _ = (stage / "marketplace/gemini-extension.json").write_bytes(
                    payload["gemini-extension.json"]
                )
                continue
            prefix = f"plugins/{channel}/"
            with zipfile.ZipFile(stage / f"{channel}.zip", "w") as archive:
                for name, content in sorted(payload.items()):
                    path = stage / "marketplace" / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    _ = path.write_bytes(content)
                    if name.startswith(prefix):
                        archive.writestr(zipfile.ZipInfo(name[len(prefix) :]), content)
        _ = (stage / "marketplace/README.md").write_text(README)
        _ = (stage / "marketplace/agent-stores.json").write_bytes(
            encoded({key: item for key, item in lock.items() if key != "registry"})
        )
        if destination.is_symlink():
            raise SystemExit(f"Unexpected package symlink: {destination}")
        if destination.exists():
            if tree_digest(destination) != tree_digest(stage):
                raise SystemExit(f"Modified local package directory: {destination}")
        else:
            _ = stage.rename(destination)
    print("Packages", destination, flush=True)
    return destination


def tree_digest(path: Path) -> str:
    data: dict[str, bytes] = {}
    for item in path.rglob("*"):
        if item.is_symlink() or item.name == ".git":
            raise SystemExit(f"Unexpected package entry: {item}")
        if item.is_file():
            data[str(item.relative_to(path))] = item.read_bytes()
    return fingerprint(data)


def check_endpoints() -> None:
    def metadata(path: str) -> dict[str, str | list[str]]:
        connection = HTTPSConnection(HOST, timeout=15)
        try:
            connection.request("GET", "/.well-known/" + path)
            response = connection.getresponse()
            if response.status != 200:
                raise SystemExit(f"OAuth discovery failed: HTTP {response.status}")
            data = cast("dict[str, str | list[str]]", json.loads(response.read(65536)))
            return data
        finally:
            connection.close()

    resource = metadata("oauth-protected-resource" + CLIENTS["resource_path"])
    auth = metadata("oauth-authorization-server")
    if (
        resource["resource"] != RESOURCE
        or resource["authorization_servers"] != [ORIGIN]
        or auth["issuer"] != ORIGIN
        or "S256" not in auth["code_challenge_methods_supported"]
        or auth["registration_endpoint"] != OAUTH + "/register"
        or auth["authorization_endpoint"] != OAUTH + "/authorize"
        or auth["token_endpoint"] != OAUTH + "/token"
    ):
        raise SystemExit("Production OAuth discovery differs from the plugin")


def publish_marketplace(source: Path, remote: str) -> None:
    """Publish only the generated tree to a dedicated repository. Never check out remote files."""
    with tempfile.TemporaryDirectory() as temp:
        env = {
            key: value
            for key, value in os.environ.items()
            if key
            not in {
                "GIT_DIR",
                "GIT_WORK_TREE",
                "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY",
                "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                "GIT_COMMON_DIR",
            }
        }
        env["GIT_TERMINAL_PROMPT"] = "0"

        def git(*args: str) -> str:
            return subprocess.check_output(
                ["git", *args],
                cwd=temp,
                text=True,
                env=env,
                timeout=120,
            ).strip()

        _ = git("init", "-q")
        _ = git("config", "core.autocrlf", "false")
        _ = git("config", "user.name", "Linnex")
        _ = git("config", "user.email", f"noreply@{HOST}")
        _ = git("remote", "add", "origin", remote)
        branch = "refs/heads/main"
        parent: list[str] = []
        same_release = False
        if git("ls-remote", "--heads", "origin"):
            _ = git("fetch", "-q", "--depth=1", "origin", branch)
            old = read_lock(git("show", "FETCH_HEAD:agent-stores.json"))
            current = read_lock((source / "agent-stores.json").read_bytes())
            if not old or not old.keys() <= current.keys():
                raise SystemExit("Unexpected plugin repository layout")
            for channel, previous in old.items():
                if current[channel] != previous and current[channel]["patch"] <= previous["patch"]:
                    raise SystemExit(f"{channel}: stale release or version collision")
            same_release = current == old
            parent = ["-p", "FETCH_HEAD"]
        _ = shutil.copytree(source, temp, dirs_exist_ok=True)
        _ = git("add", "--force", "--all")
        tree = git("write-tree")
        if parent and git("rev-parse", "FETCH_HEAD^{tree}") == tree:
            print("Git marketplace unchanged")
            return
        if same_release:
            raise SystemExit("Git marketplace contents differ for the same versions")
        if parent and git("diff", "--cached", "--name-only", "--diff-filter=D", "FETCH_HEAD"):
            raise SystemExit("Unexpected files in the remote marketplace. Review before removal")
        commit = git("commit-tree", tree, *parent, "-m", "Release Linnex agent plugins")
        _ = git("push", "origin", f"{commit}:{branch}")
        if git("ls-remote", "origin", branch).split()[0] != commit:
            raise SystemExit("Git marketplace publication not confirmed")
        print("Git marketplace updated", commit)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("action", choices=("build", "update", "check", "release"))
    _ = parser.add_argument("--output", type=Path)
    args = parser.parse_args(namespace=Options())
    lock = versions(args.action == "update")
    remote = os.getenv("LINNEX_PLUGIN_REPOSITORY", "")
    registry = os.getenv("LINNEX_MCP_REGISTRY", "0")
    if args.action in {"release", "check"}:
        if registry not in {"0", "1"}:
            raise SystemExit("LINNEX_MCP_REGISTRY must be 0 or 1")
        if registry == "1" and not shutil.which("mcp-publisher"):
            raise SystemExit("Install mcp-publisher before enabling the registry")
        if remote and not re.fullmatch(r"(git@[\w.-]+:|https://[\w.-]+/)[\w.-]+/[\w.-]+", remote):
            raise SystemExit("Use a dedicated Git repository without embedded credentials")
    if args.action == "check":
        return
    output = build(args.output, lock)
    if args.action != "release":
        return
    if remote or registry == "1":
        check_endpoints()
    if registry == "1":
        _ = subprocess.run(
            ["mcp-publisher", "publish", "--skip-existing", str(output / "server.json")],
            check=True,
            timeout=180,
        )
    else:
        print("MCP Registry disabled")
    if remote:
        publish_marketplace(output / "marketplace", remote)
    else:
        print("Git marketplace disabled")
    print("Public review is separate. See .cursor/skills/agent-distribution/SKILL.md")


if __name__ == "__main__":
    main()
