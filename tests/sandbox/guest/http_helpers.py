from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path

from httpx2 import AsyncClient

from core.config import get_settings
from core.files.types import ext_to_mime
from core.sandbox.guest.models import (
    CodeAgentNodeStatusResponse,
    CodeAgentSourceFile,
)
from core.types import JsonArray, parse_json_object
from scripts.testing.sandbox_kata import local_kit, read_project
from tests.files.chunked_upload_helpers import (
    chunked_upload_file,
    code_agent_source_upload_spec_json,
)

EXAMPLES_ROOT = Path(__file__).resolve().parents[3] / "sdk" / "sandbox" / "examples"

FLOWS_FILES_PREFIX = "/flows/api/v1/files"
NAMESPACE_HEADER = {"X-Platform-Namespace": "default"}


def code_agent_headers(auth_headers: Mapping[str, str]) -> dict[str, str]:
    return {**auth_headers, **NAMESPACE_HEADER}


def example_bytes(*relative: str) -> bytes:
    path = EXAMPLES_ROOT.joinpath(*relative)
    payload = path.read_bytes()
    if len(payload) == 0:
        raise ValueError(f"{path} is empty")
    return payload


def generic_architecture() -> str:
    env = parse_json_object((local_kit() / "sdk/generic/environment.json").read_bytes())
    architecture = env["architecture"]
    assert isinstance(architecture, str) and architecture in {"arm64", "amd64"}
    return architecture


def example_lua_project() -> dict[str, bytes]:
    lock = example_bytes("lua_tool", f"{generic_architecture()}.lock")
    files = {name: example_bytes("lua_tool", name) for name in ("report.lua", "assemble.sh")}
    files["sandbox.toml"] = example_bytes("lua_tool", "project.toml") + lock
    return files


def example_ruby_project() -> dict[str, bytes]:
    return read_project(EXAMPLES_ROOT / "ruby_report")


def example_node_project() -> dict[str, bytes]:
    return read_project(EXAMPLES_ROOT / "node_links")


def example_main_py_bytes() -> bytes:
    return example_bytes("cli_python", "main.py")


def example_cli_node_bytes() -> bytes:
    # Payload контейнера — main.js, но источник — main.ts: транспиляция esbuild
    # тем же toolchain, что и UI-сборка, в момент чтения примера.
    src = EXAMPLES_ROOT / "cli_node" / "main.ts"
    esbuild = Path(__file__).resolve().parents[3] / "node_modules" / ".bin" / "esbuild"
    if not esbuild.exists():
        raise FileNotFoundError(f"esbuild not found: {esbuild}; run npm install")
    result = subprocess.run(
        [str(esbuild), str(src), "--format=cjs", "--platform=node"],
        check=True,
        capture_output=True,
    )
    payload = result.stdout
    if len(payload) == 0:
        raise ValueError(f"{src} transpiled to empty output")
    return payload


def example_a2a_python_bytes() -> bytes:
    return example_bytes("a2a_python", "server.py")


def example_fail_cli_bytes() -> bytes:
    return example_bytes("fail_cli", "main.py")


def example_interrupt_cli_bytes() -> bytes:
    return example_bytes("interrupt_cli", "main.py")


def example_effects_cli_bytes() -> bytes:
    return example_bytes("effects_cli", "main.py")


def example_llm_cli_bytes() -> bytes:
    return example_bytes("cli_llm", "main.py")


def example_echo_cli_bytes() -> bytes:
    return (
        b"import json\n"
        b"import sys\n"
        b"\n"
        b'extra = " ".join(sys.argv[1:])\n'
        b'sys.stdout.write(json.dumps({"text": extra}, ensure_ascii=False))\n'
        b'sys.stdout.write("\\n")\n'
    )


async def create_code_agent_flow(
    flows_client: AsyncClient,
    headers: Mapping[str, str],
    *,
    flow_id: str,
    node_id: str,
    invoke_argv: list[str],
    language: str = "python",
    invoke_kind: str = "cli",
    invoke_listen_port: int | None = None,
    extra_nodes: dict[str, object] | None = None,
    extra_edges: list[dict[str, object]] | None = None,
    entry: str | None = None,
    interface: dict[str, object] | None = None,
) -> None:
    node: dict[str, object] = {
        "node_type": "code_agent",
        "language": language,
        "invoke_kind": invoke_kind,
        "invoke_argv": invoke_argv,
    }
    if invoke_listen_port is not None:
        node["invoke_listen_port"] = invoke_listen_port
    nodes: dict[str, object] = {node_id: node}
    if extra_nodes is not None:
        nodes.update(extra_nodes)
    edges: list[dict[str, object]] = (
        extra_edges if extra_edges is not None else [{"from_node": node_id, "to_node": None}]
    )
    body: dict[str, object] = {
        "flow_id": flow_id,
        "name": flow_id,
        "entry": entry if entry is not None else node_id,
        "nodes": nodes,
        "edges": edges,
    }
    if interface is not None:
        body["interface"] = interface
    response = await flows_client.post(
        "/flows/api/v1/flows/",
        headers=headers,
        json=body,
    )
    assert response.status_code == 200, response.text


async def ensure_code_agent_catalog(
    flows_client: AsyncClient,
    headers: Mapping[str, str],
    *,
    flow_id: str,
    node_id: str,
) -> str:
    response = await flows_client.post(
        f"/flows/api/v1/flows/{flow_id}/nodes/{node_id}/code-agent/ensure-source",
        headers=headers,
        params={"branch_id": "default"},
    )
    assert response.status_code == 200, response.text
    payload = parse_json_object(response.content, "code_agent.ensure_source")
    catalog_id = payload.get("catalog_id")
    if not isinstance(catalog_id, str) or catalog_id.strip() == "":
        raise AssertionError(f"catalog_id missing: {payload}")
    return catalog_id


async def upload_code_agent_file(
    flows_client: AsyncClient,
    headers: Mapping[str, str],
    *,
    flow_id: str,
    node_id: str,
    original_name: str,
    content: bytes,
    branch_id: str = "default",
    relative_dir: str | None = None,
) -> str:
    suffix = Path(original_name).suffix.lower()
    complete = await chunked_upload_file(
        flows_client,
        headers,
        content=content,
        original_name=original_name,
        content_type=ext_to_mime(suffix),
        spec_json=code_agent_source_upload_spec_json(
            flow_id=flow_id,
            node_id=node_id,
            branch_id=branch_id,
            relative_dir=relative_dir,
        ),
        files_api_prefix=FLOWS_FILES_PREFIX,
    )
    assert complete.status_code == 200, complete.text
    payload = parse_json_object(complete.content, "code_agent.upload")
    file_id = payload.get("file_id")
    if not isinstance(file_id, str) or file_id.strip() == "":
        raise AssertionError(f"file_id missing: {payload}")
    return file_id


async def rebuild_code_agent(
    flows_client: AsyncClient,
    headers: Mapping[str, str],
    *,
    flow_id: str,
    node_id: str,
    invoke_argv: list[str],
    language: str = "python",
    invoke_kind: str = "cli",
    invoke_listen_port: int | None = None,
    git_url: str | None = None,
    source_sha: str | None = None,
    timeout: float = 600.0,
) -> str:
    body: dict[str, object] = {
        "language": language,
        "invoke_kind": invoke_kind,
        "invoke_argv": invoke_argv,
        "invoke_listen_port": invoke_listen_port,
        "git_url": git_url,
        "source_sha": source_sha,
    }
    response = await flows_client.post(
        f"/flows/api/v1/flows/{flow_id}/nodes/{node_id}/code-agent/rebuild",
        headers=headers,
        params={"branch_id": "default"},
        json=body,
        timeout=timeout,
    )
    assert response.status_code == 200, response.text
    payload = parse_json_object(response.content, "code_agent.rebuild")
    program_id = payload.get("program_id")
    assert isinstance(program_id, str) and len(program_id) == 64
    return program_id


async def code_agent_logs(
    flows_client: AsyncClient,
    headers: Mapping[str, str],
    *,
    flow_id: str,
    node_id: str,
) -> JsonArray:
    response = await flows_client.get(
        f"/flows/api/v1/flows/{flow_id}/nodes/{node_id}/code-agent/logs",
        headers=headers,
        params={"branch_id": "default"},
    )
    assert response.status_code == 200, response.text
    payload = parse_json_object(response.content, "code_agent.logs")
    items = payload.get("items")
    if not isinstance(items, list):
        raise AssertionError(f"logs items missing: {payload}")
    return items


def guest_proxy_urls() -> tuple[str, str]:
    settings = get_settings()
    flows_base = settings.server.get_service_url("flows").rstrip("/")
    gateway = settings.server.get_service_url("sandbox").rstrip("/")
    if flows_base.strip() == "":
        raise RuntimeError("flows service url is required")
    if gateway.strip() == "":
        raise RuntimeError("sandbox service url is required")
    return f"{flows_base}/flows/api/v1/llm/v1", gateway


async def code_agent_status_files(
    flows_client: AsyncClient,
    headers: Mapping[str, str],
    *,
    flow_id: str,
    node_id: str,
) -> tuple[str, list[CodeAgentSourceFile]]:
    response = await flows_client.get(
        f"/flows/api/v1/flows/{flow_id}/nodes/{node_id}/code-agent",
        headers=headers,
        params={"branch_id": "default"},
    )
    assert response.status_code == 200, response.text
    payload = parse_json_object(response.content, "code_agent.status")
    catalog_id = payload.get("catalog_id")
    if not isinstance(catalog_id, str) or catalog_id.strip() == "":
        raise AssertionError(f"catalog_id missing: {payload}")
    raw_files = payload.get("files")
    if not isinstance(raw_files, list):
        raise AssertionError(f"files missing: {payload}")
    files = [CodeAgentSourceFile.model_validate(item) for item in raw_files]
    return catalog_id, files


async def import_code_agent_git(
    flows_client: AsyncClient,
    headers: Mapping[str, str],
    *,
    flow_id: str,
    node_id: str,
    git_url: str,
    source_sha: str,
) -> CodeAgentNodeStatusResponse:
    response = await flows_client.post(
        f"/flows/api/v1/flows/{flow_id}/nodes/{node_id}/code-agent/import-git",
        headers=headers,
        params={"branch_id": "default"},
        json={"git_url": git_url, "source_sha": source_sha},
        timeout=180.0,
    )
    assert response.status_code == 200, response.text
    return CodeAgentNodeStatusResponse.model_validate(
        parse_json_object(response.content, "code_agent.import_git")
    )
