"""Живой JSON-RPC к language servers code_node на пяти языках. Без моков LS."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from time import perf_counter

import pytest
from httpx2 import AsyncClient

from core.capabilities.models import CAPABILITY_LANGUAGES, CapabilityLanguage
from core.clients.sandbox_client import SandboxClient
from tests.capabilities.code_lsp_helpers import (
    assert_lsp_ws_closed_policy,
    connect_code_lsp_ws,
    create_code_lsp_session,
    default_lsp_source,
    labels_contain,
    lsp_position_after,
    session_request,
)
from tests.sandbox.debug_samples import record_latency

_COMPLETION_AFTER: dict[CapabilityLanguage, tuple[tuple[str, str], ...]] = {
    "python": (("json.", "loads"), ("files.", "create")),
    "javascript": (("lodash.", "get"),),
    "typescript": (("lodash.", "get"),),
    "go": (("json.", "Marshal"),),
    "csharp": (("JsonSerializer.", "Serialize"), ("files.", "Create")),
}

_HOVER_NEEDLE: dict[CapabilityLanguage, str] = {
    "python": "create(content",
    "javascript": "get(args",
    "typescript": "get(args",
    "go": "Marshal(args",
    "csharp": "Create(new",
}

_DIAGNOSTIC_NEEDLE: dict[CapabilityLanguage, str | None] = {
    "python": "httpx",
    "javascript": "left-pad",
    "typescript": "left-pad",
    "go": "github.com/not-allowed/mod",
    "csharp": None,
}


@pytest.mark.asyncio
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_code_lsp_language_server_jsonrpc(
    language: CapabilityLanguage,
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    auth_token_system: str,
    unique_id: str,
) -> None:
    _ = sandbox_services
    request = session_request(language, unique_id)
    source = request.source
    async with asyncio.timeout(10):
        first = await create_code_lsp_session(flows_client_http, auth_headers_system, session_request(language, unique_id + "_first"))
    async with asyncio.timeout(20), connect_code_lsp_ws(auth_token_system, first.ws_path) as cold:
        _ = await cold.initialize(first)
    begin = perf_counter()
    async with asyncio.timeout(3):
        session = await create_code_lsp_session(flows_client_http, auth_headers_system, request)
    creation = perf_counter() - begin
    assert first.session_id != session.session_id
    assert first.document_uri != session.document_uri
    assert session.language == language
    assert session.ws_path == f"/flows/api/v1/code/lsp/ws/{language}/{session.session_id}"
    assert session.ws_path.startswith("/flows/api/v1/code/lsp/ws/")
    assert unique_id in source

    begin = perf_counter()
    # One budget includes the handshake and all RPCs. A hung completion
    # must not consume a new full timeout for each cursor position.
    async with asyncio.timeout(15), connect_code_lsp_ws(auth_token_system, session.ws_path) as rpc:
        _ = await rpc.initialize(session)
        initialized = perf_counter() - begin
        await rpc.did_open(session, source)
        await rpc.wait_completions(session.document_uri, source, _COMPLETION_AFTER[language])
        hover = await rpc.wait_hover_text(session.document_uri, source, _HOVER_NEEDLE[language])
        assert hover.strip() != ""
        ready = perf_counter() - begin
        record_latency(language, session=creation, initialize=initialized, completion_and_hover=ready)
        assert ready < 10, (language, ready)
        diagnostic_needle = _DIAGNOSTIC_NEEDLE[language]
        if diagnostic_needle is not None:
            message = await rpc.wait_error_diagnostic(session.document_uri, diagnostic_needle)
            assert diagnostic_needle in message


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["python", "javascript", "typescript"])
@pytest.mark.usefixtures("sandbox_services")
async def test_parallel_editors_do_not_share_user_bindings(
    language: CapabilityLanguage, flows_client_http: AsyncClient, auth_headers_system: Mapping[str, str],
    auth_token_system: str, unique_id: str,
) -> None:
    """Exercise different schemas of the same language on two live connections."""
    keys = [f"var_{unique_id}_{suffix}" for suffix in ("left", "right")]
    if language == "python":
        needle = 'variables["'
        source = 'async def run(args, state):\r\n    return ("🚀", variables[""])\r\n'
    else:
        needle = "variables."
        source = 'async function run(args, state) {\r\n  return ["🚀", variables.];\r\n}'
    position = lsp_position_after(source, needle)

    async def inspect(key: str):
        request = session_request(language, unique_id)
        request.source = source
        request.variable_keys = [key]
        session = await create_code_lsp_session(flows_client_http, auth_headers_system, request)
        async with connect_code_lsp_ws(auth_token_system, session.ws_path) as rpc:
            _ = await rpc.initialize(session)
            await rpc.did_open(session, source)
            await rpc.wait_completions(session.document_uri, source, ((needle, key),))
            labels = await rpc.completion_labels(session.document_uri, *position)
            assert [name for name in keys if labels_contain(labels, name)] == [key]
            return session.root_uri

    async with asyncio.timeout(12), asyncio.TaskGroup() as group:
        editors = [group.create_task(inspect(key)) for key in keys]
    assert len({task.result() for task in editors}) == 2


@pytest.mark.asyncio
async def test_documentation_cache_keeps_language_and_callers_isolated(sandbox_client: SandboxClient) -> None:
    async def read_all():
        return await asyncio.gather(*(sandbox_client.get_documentation(lang) for lang in CAPABILITY_LANGUAGES))

    catalogs = await read_all()
    assert [doc.language for doc in catalogs] == list(CAPABILITY_LANGUAGES)
    original = [doc.model_dump_json() for doc in catalogs]
    for doc in catalogs:
        assert len(doc.capabilities) > 0
        doc.capabilities.clear()
        doc.markdown = "local edit"
    async with asyncio.timeout(1):
        fresh = await read_all()
    assert [doc.model_dump_json() for doc in fresh] == original


@pytest.mark.asyncio
async def test_code_lsp_ws_without_cookie_closes_1008(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    unique_id: str,
) -> None:
    _ = sandbox_services
    session = await create_code_lsp_session(
        flows_client_http,
        auth_headers_system,
        session_request("python", unique_id),
    )
    await assert_lsp_ws_closed_policy(None, session.ws_path)


@pytest.mark.asyncio
async def test_code_lsp_ws_unknown_session_closes_1008(
    sandbox_services: dict[str, str],
    unique_id: str,
) -> None:
    _ = sandbox_services
    await assert_lsp_ws_closed_policy(
        None,
        f"/flows/api/v1/code/lsp/ws/python/{unique_id}",
    )


@pytest.mark.asyncio
async def test_code_lsp_ws_unknown_session_with_cookie_closes_1008(
    sandbox_services: dict[str, str],
    auth_token_system: str,
    unique_id: str,
) -> None:
    _ = sandbox_services
    await assert_lsp_ws_closed_policy(
        auth_token_system,
        f"/flows/api/v1/code/lsp/ws/python/{unique_id}",
    )


@pytest.mark.asyncio
async def test_code_lsp_session_post_without_auth(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    unique_id: str,
) -> None:
    _ = sandbox_services
    response = await flows_client_http.post(
        "/flows/api/v1/code/lsp/session",
        json={
            "language": "python",
            "source": default_lsp_source("python", unique_id),
        },
    )
    assert response.status_code in {401, 403}
