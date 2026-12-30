"""Contract, discovery and authenticated client against the Flows app."""

import asyncio
import base64
import csv
import json
import os
import re
import shlex
import sys
from html import unescape
from pathlib import Path
from time import time
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

import httpx2
import pytest
from platform_sdk.actions import AgentClient
from platform_sdk.cli import _parser, _with_client
from platform_sdk.commands import cmd_guide, cmd_init
from platform_sdk.context_store import PlatformContext
from platform_sdk.errors import PlatformCliError
from platform_sdk.http import PlatformClient
from platform_sdk.json_types import JsonObject
from platform_sdk.mcp import AgentSession

from apps.flows.tools.builtin_catalog import builtin_tools
from core.capabilities.action_engine import ActionEngine
from core.capabilities.calendar_capabilities import (
    CALENDAR,
    MeetingSchedule,
    MeetingWindow,
    _schedule,
)
from core.capabilities.catalog import DOMAINS, read_definitions
from core.capabilities.domain import CapabilityDomain, contract_fingerprint
from core.capabilities.models import DelegatedRead
from core.capabilities.wiki_capabilities import WIKI
from core.clients.service_client import ServiceClientError
from core.files.checksum import compute_content_checksum_sha256
from core.files.selection import QuoteRange
from core.identity.mcp_access import PROTECTED_METADATA, SCOPE, SCOPES, grant_key
from core.identity.mcp_clients import HOSTED, OAUTH_PATH, REGISTRY_NAME, RESOURCE_PATH
from core.identity.pkce import pkce_challenge_s256
from scripts.build.agent_sdk import agent_sources
from scripts.build.capabilities import catalog_snapshot, discover_tools
from scripts.gates.flows.tool_contracts import _required_sources
from tests.fixtures.wiki import API_PREFIX, PAGES_URL
from tests.networkle.memory_test_helpers import ensure_memory_namespace
from tests.office.access_helpers import create_public_catalog, upload_txt_document
from tests.office.helpers import enable_catalog_rag_index
from tests.rag.helpers import upload_rag_document_bytes, wait_rag_document_status
from tests.sdk.mail_access import verify_mailbox
from tests.stock.test_stock_api import _done_inbound, _make_product, _make_warehouse
from tests.sync.api._helpers import seed_namespace_via_repo
from tests.worktracker.helpers.restricted import restricted_question


def test_quote_range_requires_a_unique_verbatim_match() -> None:
    assert QuoteRange.locate("📄 Оплата по счёту", "Оплата") == QuoteRange(start=2, end=8)
    for snippet in ("", " ", "аа", "другой текст", "а" * 4097):
        assert QuoteRange.locate("а" * 4097, snippet) is None


def test_guide_invocations_match_parser(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cmd_guide() == 0
    guide = capsys.readouterr().out
    assert cmd_init(tmp_path, "demo", "Demo") == 0
    for text in (guide, (tmp_path / "AGENTS.md").read_text()):
        examples = re.findall(r"`platform ([^`]+)`", text)
        assert len(examples) >= 8
        for example in examples:
            command, _, rest = example.partition(" ")
            for variant in rest.split("|"):
                args = [command, *shlex.split(variant)]
                _parser(args).parse_args(args)


@pytest.mark.parametrize("pattern", ["*.py", "flow.yaml"])
def test_tool_check_rejects_missing_sources(tmp_path: Path, pattern: str) -> None:
    with pytest.raises(ValueError, match="No files matching"):
        _required_sources(tmp_path, pattern)


def test_approval_tracks_execution_contract_independently_of_help() -> None:
    definition = WIKI["get_markdown"].definition
    original = WIKI.read_route("get_markdown").fingerprint
    updated = definition.model_copy(update={"title": "Read", "description": "New instructions"})
    assert original == contract_fingerprint(updated, "wiki", "wiki_page_id", ("read",))
    assert original != contract_fingerprint(updated, "frontend", "wiki_page_id", ("read",))
    assert original != contract_fingerprint(updated, "wiki", None, ("read",))
    assert original != contract_fingerprint(updated, "wiki", "wiki_page_id", ("update",))
    for key in ("input_schema", "output_schema"):
        changed = definition.model_copy(update={key: {}})
        assert original != contract_fingerprint(changed, "wiki", "wiki_page_id", ("read",))


def test_new_method_needs_no_independent_registration() -> None:
    # Build a fresh copy of a domain without mutating the application singleton.
    methods = list(read_definitions().values())
    before = agent_sources(methods)
    pilot = CapabilityDomain("example", tags=["example"])
    source = CALENDAR["list"]
    pilot.declare(
        "schedule",
        source.definition.title,
        source.definition.description,
        MeetingWindow,
        _schedule,
        response=MeetingSchedule,
        connected=True,
        effects=("read",),
    )
    definition = pilot["schedule"].definition
    assert definition.require_tool_id() == "example_schedule"
    after = agent_sources([*methods, definition])
    assert set(before) == set(after)
    for file in before:
        assert "example_schedule" not in before[file] and "example_schedule" in after[file]
    assert agent_sources(list(reversed(methods))) == before
    with pytest.raises(ValueError, match="Duplicate SDK action"):
        agent_sources([*methods, definition, definition])
    with pytest.raises(ValueError, match="No connected actions"):
        agent_sources([])
    with pytest.raises(ValueError, match="typed, side-effect-free reads"):
        pilot.declare(
            "unsafe",
            "Unsafe",
            "Test",
            MeetingWindow,
            _schedule,
            response=MeetingSchedule,
            connected=True,
            effects=("write",),
        )


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_method_lifecycle_across_live_catalog_and_artifacts(
    client, auth_token_system, sync_service, unused_tcp_port: int,
):
    """The extra operation exists only for the lifetime of a separate Flows process."""
    before = catalog_snapshot()
    context = PlatformContext("test", "http://localhost", auth_token_system, "system")
    transport = PlatformClient(context, http=client, timeout=30)
    session = AgentSession(transport)
    original = {tool.name for tool in await session.tools()}
    assert "calendar_pilot_window" not in original
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "tests.sdk.catalog_process",
        str(unused_tcp_port),
        env={**os.environ, "NO_PROXY": "*", "no_proxy": "*"},
        stdin=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(165):
            await process.communicate(auth_token_system.encode())
        assert process.returncode == 0
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    assert catalog_snapshot() == before
    assert "calendar_pilot_window" not in builtin_tools()
    assert {tool.name for tool in await session.tools()} == original
    with pytest.raises(PlatformCliError, match="Unknown method"):
        await session.call("linnex_help", {"method": "calendar.pilot_window"})
    argv = ["calendar", "pilot-window"]
    with pytest.raises(PlatformCliError, match="Unavailable method"):
        await _with_client(transport, _parser(argv).parse_args(argv))


def test_standalone_discovery_rejects_untrusted_and_duplicate_sources(tmp_path):
    with pytest.raises(ValueError, match="Missing tool sources"):
        discover_tools(tmp_path)
    package = tmp_path / "apps/flows/tools"
    runtime = tmp_path / "apps/flows/src/tools"
    bundles = tmp_path / "apps/flows/bundles"
    for folder in (package, runtime, bundles):
        folder.mkdir(parents=True)
        (folder / "__init__.py").touch()
    (bundles / "custom.py").write_text("private = sandbox_tool()")
    with pytest.raises(ValueError, match="No standalone"):
        discover_tools(tmp_path)
    source = package / "tools.py"
    source.write_text("raise RuntimeError()\nexample: SandboxTool = sandbox_tool()")
    assert discover_tools(tmp_path) == {"apps.flows.tools.tools": ("example",)}
    other = runtime / "commands.py"
    other.write_text("@SandboxTool.declare()\nasync def example(): pass")
    with pytest.raises(ValueError, match="Duplicate tool example"):
        discover_tools(tmp_path)
    other.unlink()
    source.unlink()
    with pytest.raises(ValueError, match="No standalone"):
        discover_tools(tmp_path)


def test_snapshot_has_one_definition_per_binding() -> None:
    tools = builtin_tools()
    for path, expected in catalog_snapshot().items():
        assert path.read_text() == expected
    # This historical inventory catches deletions even if the generator and
    # all consumers silently lose the same name together.
    root = Path(__file__).resolve().parents[2]
    baseline = root / "docs/research/linnex-agent-access/migration.csv"
    with baseline.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    published = json.loads((root / "apps/sandbox/capabilities.json").read_bytes())
    bindings = {entry["name"]: entry.get("tool_id") for entry in published}
    assert rows and len(bindings) == len(published)
    assert {row["builtin"] for row in rows if row["builtin"]} <= tools.keys()
    assert {row["capability"] for row in rows if row["capability"]} <= bindings.keys()
    pairs = [(row["capability"], row["builtin"]) for row in rows if row["link"] == "paired"]
    assert pairs and all(bindings[name] == tool for name, tool in pairs)
    assert tools["calendar_list"].parameters_model is CALENDAR["list"].payload
    assert tools["wiki_get_markdown"].parameters_model is WIKI["get_markdown"].payload
    assert not WIKI["create_page"].connected
    assert not WIKI["delete_page"].connected
    assert all(
        method.effects == ("read",) for domain in DOMAINS for method in domain if method.connected
    )


@pytest.mark.asyncio
async def test_help_search_pages_in_mcp_and_cli(client, auth_token_system, di) -> None:
    context = PlatformContext("test", "http://localhost", auth_token_system, "system")
    transport = PlatformClient(context, http=client, timeout=30)
    session = AgentSession(transport)
    methods = di.platform_domains.connected
    for term, tool in (
        ("память", "networkle_memory_recall"),
        ("цитату в документах", "rag_search"),
        ("готовность индекса", "documents_catalog_rag_status"),
        ("задачи", "worktracker_list"),
    ):
        result = await session.call("linnex_help", {"query": term})
        matches = result["matches"]
        assert isinstance(matches, list)
        assert any(isinstance(match, dict) and match.get("name") == tool for match in matches)
    query = " ".join(method.definition.name for method in methods.values())
    page = await session.call("linnex_help", {"query": query})
    cursor = page["nextCursor"]
    invalid_searches: tuple[JsonObject, ...] = (
        {"query": query + " and", "cursor": cursor},
        {"method": "calendar.list", "cursor": cursor},
        {"query": query, "cursor": "5.expired"},
    )
    for invalid in invalid_searches:
        with pytest.raises(PlatformCliError, match="invalid arguments"):
            await session.call("linnex_help", invalid)
    seen = set()
    while True:
        matches = page["matches"]
        assert isinstance(matches, list) and 1 <= len(matches) <= 5
        for match in matches:
            assert isinstance(match, dict)
            name = match["name"]
            assert isinstance(name, str)
            assert name not in seen
            seen.add(name)
            assert match["required"] == methods[name].definition.input_schema.get("required", [])
            assert match["effects"] == ["read"]
        if "nextCursor" not in page:
            break
        page = await session.call("linnex_help", {"query": query, "cursor": page["nextCursor"]})
    assert seen == set(methods)


@pytest.mark.asyncio
async def test_company_catalog_and_help(client, auth_token_system, di) -> None:
    from core.integrations.mcp import MCP_PROTOCOL_VERSION

    params: JsonObject = {"_meta": {"linnex/pageSize": 3}}
    headers = {"MCP-Protocol-Version": MCP_PROTOCOL_VERSION}
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": params}
    paged = []
    while True:
        response = await client.post(RESOURCE_PATH, headers=headers, json=rpc)
        page = response.json()["result"]
        assert 1 <= len(page["tools"]) <= 3
        paged.extend(tool["name"] for tool in page["tools"])
        assert len(paged) == len(set(paged))
        if "nextCursor" not in page:
            break
        params["cursor"] = page["nextCursor"]
    params["cursor"] = "3.expired"
    invalid = await client.post(RESOURCE_PATH, headers=headers, json=rpc)
    assert invalid.json()["error"]["code"] == -32602
    context = PlatformContext("test", "http://localhost", auth_token_system, "system")
    transport = PlatformClient(context, http=client, timeout=30)
    session = AgentSession(transport)
    tools = await session.tools()
    names = {item.name for item in tools}
    assert len(tools) == len(names)
    assert paged == [tool.name for tool in tools]
    assert names == {"linnex_help", *di.platform_domains.connected}
    assert {"wiki_get_markdown", "calendar_list"} <= names
    assert names.isdisjoint({"wiki_delete_page", "sandbox_codegen", "platform_request"})
    help_page = await session.call("linnex_help", {"method": "wiki.get_markdown"})
    assert help_page["cli"] == "platform wiki get-markdown"
    assert isinstance(help_page["usage"], dict)
    assert help_page["usage"]["stdin"] == "platform wiki get-markdown --args -"
    none = await session.call("linnex_help", {"query": "unsupportedactionxyz"})
    assert isinstance(none["next"], str) and "tools/list" in none["next"]
    assert none["matches"] == []
    assert isinstance(help_page["tool"], dict)
    assert help_page["tool"]["inputSchema"] == WIKI["get_markdown"].definition.input_schema
    matches = await session.call("linnex_help", {"query": "calendar.list"})
    hits = matches["matches"]
    assert isinstance(hits, list) and hits and isinstance(hits[0], dict)
    assert hits[0]["method"] == "calendar.list"
    with pytest.raises(PlatformCliError, match="Unknown method"):
        await session.call("wiki_delete_page", {"wiki_page_id": "invalid"})
    with pytest.raises(PlatformCliError):
        await session.call("linnex_help", {"method": "wiki.delete_page"})
    with pytest.raises(PlatformCliError):
        await session.call("calendar_list", {"company_id": "other"})
    denied = await client.post(
        RESOURCE_PATH,
        headers={"origin": "https://other.invalid"},
        json={"jsonrpc": "2.0", "method": "initialize", "id": 1},
    )
    assert denied.status_code == 403


def test_large_utf8_results_are_not_partially_disclosed() -> None:
    from apps.flows.src.api.v1.agent_mcp import _MAX_RESULT_BYTES, _result

    result = _result({"text": "Я" * (_MAX_RESULT_BYTES // 2)})
    assert result.is_error and result.structured_content is None
    assert result.meta == {"linnex/error": "result_too_large"}
    text = result.content[0]["text"]
    assert isinstance(text, str) and "smaller page" in text


@pytest.mark.asyncio
async def test_targeted_grants_are_isolated(di, wiki_page):
    info = di.platform_domains.connected
    wiki = info["wiki_get_markdown"]
    field = "wiki_page_id"
    chosen = wiki_page[field]
    restricted = wiki.restricted(chosen)
    assert restricted is not None
    assert restricted.definition.input_schema["properties"][field]["enum"] == [chosen]
    assert "enum" not in wiki.definition.input_schema["properties"][field]
    with pytest.raises(PermissionError):
        await restricted.call({field: "unapproved_page"})
    assert info["mail_list_bindings"].restricted("one_mailbox") is None
    assert info["sync_list_channels"].restricted("one_channel") is None
    for name, target in (
        ("mail_get_message", "mailbox_binding_id"),
        ("sync_list_thread_messages", "channel_id"),
    ):
        bound = info[name].restricted("selected")
        assert bound is not None
        with pytest.raises(PermissionError):
            await bound.call({target: "other"})


@pytest.mark.asyncio
async def test_calendar_through_sdk_and_cli(client, auth_token_system, sync_service) -> None:
    context = PlatformContext("test", "http://localhost", auth_token_system, "system")
    transport = PlatformClient(context, http=client, timeout=30)
    sdk = AgentClient(transport)
    start, end = "2025-02-01T08:00:00Z", "2025-02-01T09:00:00Z"
    schedule = await sdk.calendar.list(start_at=start, end_at=end, limit=5)
    assert "source" in schedule and "complete_calendar" in schedule
    assert schedule["source"] == "sync"
    assert schedule["complete_calendar"] is False
    assert schedule["limit_reached"] is (schedule["next_offset"] is not None)
    assert isinstance((await sdk.sync.list_channels(limit=5))["items"], list)
    agents = await sdk.flows.list(limit=2)
    assert len(agents["items"]) <= 2
    assert all(
        set(agent) == {"name", "flow_id", "description", "version"} for agent in agents["items"]
    )
    mailboxes = await sdk.mail.list_bindings()
    assert all(
        set(item) == {"mailbox_binding_id", "email_address", "kind", "is_default"}
        for item in mailboxes["items"]
    )
    argv = ["calendar", "list", "--start-at", start, "--end-at", end, "--limit", "5"]
    assert await _with_client(transport, _parser(argv).parse_args(argv)) == 0
    with pytest.raises(PlatformCliError):
        await sdk.calendar.list(start_at=end, end_at=start)


@pytest.mark.asyncio
async def test_wiki_read_through_mcp(client, auth_token_system, wiki_page, wiki_namespace):
    transport = PlatformClient(
        PlatformContext("test", "http://localhost", auth_token_system, "system"),
        namespace=wiki_namespace,
        http=client,
        timeout=30,
    )
    result = await AgentClient(transport).wiki.get_markdown(wiki_page_id=wiki_page["wiki_page_id"])
    assert result["wiki_page_id"] == wiki_page["wiki_page_id"]
    assert "Заголовок" in result["markdown"]
    link = f"http://localhost/wiki/p/{wiki_page['wiki_page_id']}"
    wiki = AgentClient(transport).wiki
    assert await wiki.get_markdown(wiki_page_id=link) == result
    info = await wiki.get_page(wiki_page_id=link)
    assert info["page"]["title"] == result["title"] and info["can_edit"]
    tree = await wiki.list_tree(limit=1)
    assert tree["namespace"] == wiki_namespace and tree["count"] == 1
    assert tree["items"][0]["wiki_page_id"] == result["wiki_page_id"]
    hits = await wiki.search(query="Заголовок", mode="lexical")
    assert result["wiki_page_id"] in {item["wiki_page_id"] for item in hits["items"]}
    with pytest.raises(PlatformCliError):
        await AgentClient(transport).wiki.get_markdown(wiki_page_id=link + "?token=invalid")
    with pytest.raises(PlatformCliError):
        await AgentClient(transport).wiki.get_markdown(
            wiki_page_id=link.replace("localhost", "other.invalid")
        )


async def _verify_stateless_mcp(client, resource, auth, catalog, action, previous_result):
    """Use one real, calendar-only OAuth grant across both revisions of the transport."""
    version = "2026-07-28"
    version_key = "io.modelcontextprotocol/protocolVersion"
    meta = {version_key: version, "io.modelcontextprotocol/clientCapabilities": {}}
    headers = {
        **auth,
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": version,
        "Mcp-Method": "tools/list",
    }
    frame = {"jsonrpc": "2.0", "id": 10, "method": "tools/list", "params": {"_meta": meta}}
    # No initialize, connection ID, or discovery step needed.
    listing = await client.post(resource, headers=headers, json=frame)
    assert listing.status_code == 200
    tools = listing.json()["result"]
    assert tools["tools"] == catalog["tools"]
    discovery = await client.post(
        resource,
        headers={**headers, "Mcp-Method": "server/discover"},
        json={**frame, "method": "server/discover"},
    )
    info = discovery.json()["result"]
    assert info["supportedVersions"] == [version, auth["MCP-Protocol-Version"]]
    assert info["capabilities"] == {"tools": {}, "prompts": {}}
    empty = await client.post(resource, headers={**headers, "Mcp-Method": "prompts/list"},
                              json={**frame, "method": "prompts/list"})
    assert empty.json()["result"]["prompts"] == []
    for response in (discovery, listing):
        result = response.json()["result"]
        assert response.headers["cache-control"] == "no-store"
        assert result["cacheScope"] == "private" and result["ttlMs"] == 0
        assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == REGISTRY_NAME
        assert result["resultType"] == "complete"

    call = {**frame, "method": "tools/call", "params": {**action, "_meta": meta}}
    call_headers = {**headers, "Mcp-Method": "tools/call"}
    for extra in (
        {},
        {"Mcp-Name": "linnex_help"},
        {"Mcp-Name": "=?base64?%%%?="},
        {"Mcp-Name": action["name"], "Mcp-Method": "tools/list"},
        {"Mcp-Name": action["name"], "MCP-Protocol-Version": "2025-11-25"},
    ):
        rejected = await client.post(resource, headers={**call_headers, **extra}, json=call)
        assert rejected.status_code == 400 and rejected.json()["error"]["code"] == -32020
    duplicate = await client.post(
        resource, headers=[*headers.items(), ("Mcp-Method", "tools/list")], json=frame
    )
    assert duplicate.status_code == 400 and duplicate.json()["error"]["code"] == -32020
    future = "2099-01-01"
    unsupported = await client.post(
        resource,
        headers={**headers, "MCP-Protocol-Version": future},
        json={**frame, "params": {"_meta": {**meta, version_key: future}}},
    )
    assert unsupported.status_code == 400
    error = unsupported.json()["error"]
    assert error["code"] == -32022
    assert error["data"] == {"requested": future, "supported": info["supportedVersions"]}
    unknown = await client.post(
        resource,
        headers={**headers, "Mcp-Method": "resources/list"},
        json={**frame, "method": "resources/list"},
    )
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == -32601
    blocked = await client.post(
        resource, headers={**call_headers, "Mcp-Name": "mail_list_bindings"},
        json={**call, "params": {"name": "mail_list_bindings", "_meta": meta}},
    )
    assert blocked.json()["error"]["code"] == -32602
    executed = await client.post(
        resource, headers={**call_headers, "Mcp-Name": action["name"]}, json=call
    )
    assert executed.json()["result"]["resultType"] == "complete"
    assert executed.json()["result"]["structuredContent"] == previous_result["structuredContent"]


async def _check_hosted_consent(frontend, url, headers, params, verifier):
    for failure in ("deny", "wrong_verifier", "wrong_redirect"):
        page = await frontend.get(
            url + "/authorize", headers=headers, params=params, follow_redirects=False
        )
        assert page.status_code == 200
        ticket = re.search(r'name="ticket" value="([^"]+)"', page.text)
        assert ticket
        form = {"ticket": ticket[1], "decision": "deny"}
        if failure != "deny":
            form = {"ticket": ticket[1], "only": "calendar.list"}
        result = await frontend.post(
            url + "/consent", headers=headers, data=form, follow_redirects=False
        )
        assert result.status_code == 303
        location = result.headers["location"]
        assert location.startswith(params["redirect_uri"] + "?")
        query = parse_qs(urlsplit(location).query)
        assert query["state"] == [params["state"]] and query["iss"] == [headers["Origin"]]
        if failure == "deny":
            assert query.keys() == {"state", "iss", "error"}
            assert query["error"] == ["access_denied"]
            continue
        exchange = {
            "client_id": params["client_id"],
            "grant_type": "authorization_code",
            "resource": params["resource"],
            "code": query["code"][0],
            "code_verifier": verifier,
            "redirect_uri": params["redirect_uri"],
        }
        changed = (
            {"code_verifier": "T" * 50}
            if failure == "wrong_verifier"
            else {"redirect_uri": params["redirect_uri"] + "/"}
        )
        for data in ({**exchange, **changed}, exchange):
            rejected = await frontend.post(url + "/token", data=data)
            assert rejected.status_code == 400
            body = rejected.json()
            assert body["error"] == "invalid_grant"
            assert body.keys() <= {"error", "request_id", "trace_id", "service"}
            assert exchange["code"] not in rejected.text and verifier not in rejected.text


@pytest.fixture(scope="module")
def registered_apps() -> dict[tuple[str, str], str]:
    """Reuse a public client per issuer and callback. Grants and PKCE codes are per scenario."""
    return {}


async def _registered_app(frontend_client, registered_apps, origin, callback):
    url = origin + OAUTH_PATH
    identity = (origin, callback)
    if identity not in registered_apps:
        response = await frontend_client.post(
            url + "/register",
            json={
                "redirect_uris": [callback],
                "client_name": "<app>",
                "grant_types": ["authorization_code", "refresh_token"],
            },
        )
        assert response.status_code == 201
        if callback in HOSTED:
            assert response.json()["client_name"] == HOSTED[callback]
        registered_apps[identity] = response.json()["client_id"]
    return registered_apps[identity]


async def _assistant_grant(frontend, headers, page, exchange, bindings):
    url = headers["Origin"] + OAUTH_PATH
    ticket = re.search(r'name="ticket" value="([^"]+)"', page.text)
    assert ticket
    consent = await frontend.post(url + "/consent", headers=headers, follow_redirects=False, data={
        "ticket": ticket[1], "only": "flows.run_assistant",
        "assistant": [json.dumps(ref) for ref in bindings],
    })
    assert consent.status_code == 303
    code = parse_qs(urlsplit(consent.headers["location"]).query)["code"][0]
    tokens = await frontend.post(url + "/token", data={**exchange, "code": code})
    return {
        "Authorization": "Bearer " + tokens.json()["access_token"],
        "X-Platform-Namespace": headers["X-Platform-Namespace"],
        "MCP-Protocol-Version": "2025-11-25",
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("networkle_companies_initialized")
async def test_two_companies_publish_independent_tools(
    frontend_client, client, auth_headers_system, auth_headers_company2, unique_id, registered_apps,
) -> None:
    base = "/flows/api/v1/flows"
    tenants = [("https://system.localhost", auth_headers_system), ("https://company2.localhost", auth_headers_company2)]
    bindings = []
    connected = []
    try:
        for index, (origin, credentials) in enumerate(tenants):
            headers = {**credentials, "Origin": origin, "X-Platform-Namespace": "default"}
            name = f"Tenant {index} {unique_id}"
            response = await client.post(origin + base + "/assistants", headers=headers, json={
                "name": name, "instructions": "Summarize an order.", "request_id": str(uuid4()),
            })
            assert response.status_code == 200
            ref = {key: response.json()[key] for key in ("flow_id", "version")}
            bindings.append((origin, headers, name, ref))
            publication = await client.post(origin + base + "/assistants/audience", headers=headers, json={
                **ref, "group_name": "developers",
            })
            assert publication.status_code == 200
            ref["publication_id"] = publication.json()["publication_id"]
        for index, (origin, headers, name, ref) in enumerate(bindings):
            other = bindings[1 - index][3]
            listed = await client.get(origin + base + "/assistants/choices", headers=headers)
            assert listed.status_code == 200 and other["flow_id"] not in listed.text
            assert {**ref, "name": name} in listed.json()["items"]
            callback = "http://127.0.0.1:18212/callback"
            verifier = "C" * 50
            client_id = await _registered_app(frontend_client, registered_apps, origin, callback)
            resource = origin + RESOURCE_PATH
            params = {
                "client_id": client_id, "redirect_uri": callback, "resource": resource,
                "response_type": "code", "state": "isolation",
                "code_challenge_method": "S256", "code_challenge": pkce_challenge_s256(verifier),
            }
            exchange = {
                "client_id": client_id, "redirect_uri": callback, "resource": resource,
                "grant_type": "authorization_code", "code_verifier": verifier,
            }
            page = await frontend_client.get(origin + OAUTH_PATH + "/authorize", headers=headers, params=params)
            auth = await _assistant_grant(frontend_client, headers, page, exchange, [ref])
            connected.append((resource, auth))
        for index, (resource, auth) in enumerate(connected):
            own, other = bindings[index], bindings[1 - index]
            rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
            result = await client.post(resource, headers=auth, json=rpc)
            assert result.status_code == 200
            catalog = {row["name"]: row for row in result.json()["result"]["tools"]}
            tool_id = "company_" + own[3]["flow_id"]
            assert set(catalog) == {tool_id, "linnex_help", "action_status"}
            assert catalog[tool_id]["title"] == own[2] and other[2] not in result.text
            crossed = await client.post(resource, headers=connected[1-index][1], json=rpc)
            assert crossed.status_code == 401 and "tools" not in crossed.text
            denied = await client.post(resource, headers=auth, json={
                **rpc, "method": "tools/call", "params": {
                    "name": "company_" + other[3]["flow_id"], "arguments": {"message": "Test"},
                },
            })
            assert denied.json()["error"]["code"] == -32602 and other[2] not in denied.text
    finally:
        for origin, headers, _, ref in bindings:
            deleted = await client.delete(origin + base + "/" + ref["flow_id"], headers=headers)
            assert deleted.status_code in {200, 204}


@pytest.mark.no_test_doubles(allow_mock_llm=True)
@pytest.mark.parametrize(
    "end_session",
    [
        "replay",
        *(pytest.param(uri, id=name) for uri, name in HOSTED.items()),
        "client",
        "browser",
        "approve",
        "reject",
        "revoke",
        "group",
        "expiry",
        "mail",
        "edit",
        "delegation",
        "transfer",
        "assistant",
        "rag",
        "assistant@root",
        "rag@root",
        "tasks",
        "commerce",
        pytest.param("evidence", marks=[pytest.mark.real_taskiq, pytest.mark.timeout(180)]),
        pytest.param("documents", marks=[pytest.mark.real_taskiq, pytest.mark.timeout(180)]),
    ],
)
@pytest.mark.asyncio
async def test_browser_grant(
    registered_apps: dict[tuple[str, str], str],
    mock_llm_redis,
    mock_llm_capture,
    frontend_client,
    client,
    auth_token_system,
    auth_token_system_user2,
    system_user2_id,
    wiki_client_company2,
    wiki_client_other_namespace,
    end_session,
    create_page,
    system_user_id,
    unique_id,
    di,
    app,
    wiki_client,
    wiki_namespace,
    sync_client,
    rag_client,
    office_client,
    worktracker_client,
    networkle_client,
    shop_client,
    stock_client,
    stock_di,
    geo_service,
):
    origin = "https://system.localhost" if end_session in {"assistant", "rag", "documents", "tasks", "commerce", "evidence"} else "https://localhost"
    end_session = end_session.removesuffix("@root")
    proposal = end_session in {"approve", "reject", "revoke", "expiry", "edit", "assistant", "evidence"}
    url = origin + OAUTH_PATH
    resource = origin + RESOURCE_PATH
    local_callback = "http://127.0.0.1:18212/callback"
    hosted = end_session in HOSTED
    callback = end_session if hosted else local_callback
    read_only = hosted or end_session == "client"
    display_name = HOSTED.get(callback, "&lt;app&gt;")
    if end_session == "transfer":
        auth_token_system = auth_token_system_user2
    headers = {
        "Authorization": f"Bearer {auth_token_system}",
        "Origin": origin,
        "Accept-Language": "ru",
        "X-Platform-Namespace": wiki_namespace,
    }
    verifier = "S" * 50
    metadata = await frontend_client.get(origin + PROTECTED_METADATA)
    assert metadata.json()["resource"] == resource
    server = await frontend_client.get(origin + "/.well-known/oauth-authorization-server")
    assert server.json()["issuer"] == origin
    client_id = await _registered_app(frontend_client, registered_apps, origin, callback)
    params = {
        "client_id": client_id,
        "resource": resource,
        "redirect_uri": callback,
        "response_type": "code",
        "state": "test-state",
        "code_challenge_method": "S256",
        "code_challenge": pkce_challenge_s256(verifier),
    }
    if read_only:
        params["scope"] = SCOPE
    if hosted:
        mixed = await frontend_client.post(
            url + "/register", json={"redirect_uris": [callback, local_callback]}
        )
        assert mixed.status_code == 400 and mixed.json()["error"] == "invalid_redirect_uri"
        for mismatch_uri in [local_callback, *HOSTED, callback + "/", callback + "?next=1"]:
            if mismatch_uri != callback:
                mismatch = await frontend_client.get(
                    url + "/authorize", headers=headers,
                    params={**params, "redirect_uri": mismatch_uri}, follow_redirects=False,
                )
                assert mismatch.status_code == 400 and "location" not in mismatch.headers
        await _check_hosted_consent(frontend_client, url, headers, params, verifier)
    if end_session == "client":
        for bad in (
            "http://localhost/callback",
            "http://localhost:80/callback",
            "http://localhost:9912/callback/other",
            "http://localhost:9912/callback?next=1",
            "http://localhost:9912@other.invalid/callback",
            "https://other.invalid:9912/callback",
            "http://localhost:9912/callback#fragment",
        ):
            response = await frontend_client.get(
                url + "/authorize", headers=headers, params={**params, "redirect_uri": bad}
            )
            assert response.status_code == 400
        for local, alternatives in (
            ("http://localhost:8787/callback", [
                "cursor://anysphere.cursor-mcp/oauth/callback",
                "https://www.cursor.com/agents/mcp/oauth/callback",
            ]),
            ("http://127.0.0.1:33418/", ["https://vscode.dev/redirect"]),
        ):
            registered = await frontend_client.post(
                url + "/register", json={"redirect_uris": [local, *alternatives]}
            )
            assert registered.status_code == 201
            assert registered.json()["redirect_uris"] == [local]
            for redirect in (local, *alternatives):
                result = await frontend_client.get(
                    url + "/authorize",
                    headers=headers,
                    params={
                        **params,
                        "client_id": registered.json()["client_id"],
                        "redirect_uri": redirect,
                    },
                )
                assert result.status_code == (200 if redirect == local else 400)
        for redirects in (["https://other.invalid/"], [local, "https://other.invalid/callback"]):
            bad = await frontend_client.post(url + "/register", json={"redirect_uris": redirects})
            assert bad.status_code == 400
        # A dynamic client's loopback port is still exact.
        mismatch = await frontend_client.get(
            url + "/authorize",
            headers=headers,
            params={**params, "redirect_uri": "http://127.0.0.1:18213/callback"},
        )
        assert mismatch.status_code == 400
    if end_session == "browser":
        first = await frontend_client.get(
            url + "/authorize",
            headers={"Accept": "text/html"},
            params=params,
            follow_redirects=False,
        )
        assert first.status_code == 302
        login = urlsplit(first.headers["location"])
        assert login.path == "/login" and "test-state" not in login.query
        destination = parse_qs(login.query)["redirect_uri"][0]
        assert destination.startswith(url + "/authorize?resume=")
        page = await frontend_client.get(destination, headers=headers)
        assert (await frontend_client.get(destination, headers=headers)).status_code == 400
    else:
        page = await frontend_client.get(url + "/authorize", headers=headers, params=params)
    assert page.status_code == 200
    assert f"<bdi>{display_name}</bdi>" in page.text and callback in page.text
    assert ("Облачный сервис" in page.text) == hosted
    assert ("Имя указал сам клиент" in page.text) != hosted
    ticket = re.search(r'name="ticket" value="([^"]+)"', page.text)
    assert ticket
    form = {"ticket": ticket[1], "decision": "allow", "methods": "calendar.list"}
    assert ('name="only" value="wiki.create_page"' in page.text) == (not read_only)
    destination = None
    if end_session == "group":
        assert 'name="read_group" value="wiki"' in page.text
        form = {
            "ticket": ticket[1],
            "read_group": "wiki",
            "methods": "sync.send_message",
            "target.wiki": "one_page",
        }
    warehouse = None
    if end_session == "commerce":
        await stock_di.company_init_service.init_company_stock(company_id="system")
        warehouse = await _make_warehouse(stock_client, "MC" + unique_id[:6])
        shop = await shop_client.post("/shop/api/v1/shops", json={
            "slug": "store-" + unique_id[:12].lower().replace("_", "-"), "name": "Corner " + unique_id,
        })
        assert shop.status_code == 200, shop.text
        form["target.shop"] = shop.json()["shop_id"]
        form["target.stock"] = warehouse["warehouse_id"]
        form["methods"] = [
            "shop.store", "shop.offers", "stock.warehouses", "stock.availability", "geo.route", "geo.suggest",
        ]
    if end_session in {"documents", "evidence"}:
        folder = await create_public_catalog(office_client, headers, unique_id)
        form["target.documents"] = folder
        form["methods"] = ["documents.list_catalog", "documents.catalog_rag_status", "documents.find"]
    if end_session == "tasks":
        form["methods"] = ["worktracker.list", "worktracker.get"]
    knowledge = "docs_" + unique_id
    if end_session == "rag":
        assert 'name="target.rag"' in page.text and 'name="partition.rag"' in page.text
        form.update({"methods": "rag.search", "target.rag": knowledge})
        incomplete = await frontend_client.post(url + "/consent", headers=headers, data=form)
        assert incomplete.status_code == 400
        form["partition.rag"] = "contracts"
    mailbox = "inbox_" + unique_id
    if end_session == "mail":
        form["methods"] = ["mail.search_messages", "mail.get_message", "mail.get_thread"]
        form["target.mail"] = mailbox
    edit_id = None
    child = trunk = None
    if end_session == "transfer":
        form["methods"] = ["wiki.get_markdown"]
    if end_session == "delegation":
        trunk = await create_page("Parent " + unique_id)
        child = await create_page(
            "Child " + unique_id, parent_page_id=trunk["wiki_page_id"], markdown="Inside the grant"
        )
        form["methods"] = ["wiki.get_markdown"]
        form["target.wiki"] = child["wiki_page_id"]
    if end_session == "assistant":
        form["methods"] = ["flows.create_assistant", "flows.revise_assistant", "flows.run_assistant", "flows.inspect", "flows.list"]
    elif end_session == "edit":
        edit_id = (await create_page("Edit " + unique_id, markdown="Original"))["wiki_page_id"]
        form["methods"] = ["wiki.update_markdown", "wiki.get_markdown"]
        form["target.wiki"] = edit_id
    elif end_session == "approve":
        destination = await _conversation(sync_client, headers, wiki_namespace)
        form["methods"] = [
            "wiki.create_page",
            "sync.list_messages",
            "sync.list_threads",
            "sync.list_thread_messages",
            "sync.send_message",
        ]
        form["target.sync"] = destination["channel_id"]
    elif end_session == "evidence":
        form["target.networkle"] = "orders-" + unique_id
        form["methods"] = [
            "networkle.memory_import", "networkle.memory_recall", "networkle.search_entities", "documents.find",
        ]
    elif proposal:
        form["methods"] = "wiki.create_page"
    assert 'name="only" value="calendar.list"' in page.text
    if end_session == "browser":
        form = {"ticket": ticket[1], "only": "calendar.list", "methods": "wiki.get_markdown"}
        ambiguous = await frontend_client.post(
            url + "/consent", headers=headers, data={**form, "decision": "allow"}
        )
        assert ambiguous.status_code == 400
    denied = await frontend_client.post(
        url + "/consent", headers={**headers, "Origin": "https://other.invalid"}, data=form
    )
    assert denied.status_code == 403
    approved = await frontend_client.post(
        url + "/consent", headers=headers, data=form, follow_redirects=False
    )
    assert approved.status_code == 303
    location = approved.headers["location"]
    assert location.startswith(callback + "?")
    query = parse_qs(urlsplit(location).query)
    assert query["iss"] == [origin] and query["state"] == ["test-state"]
    exchange = {
        "client_id": client_id,
        "grant_type": "authorization_code",
        "code": query["code"][0],
        "redirect_uri": callback,
        "resource": resource,
        "code_verifier": verifier,
    }
    tokens = await frontend_client.post(url + "/token", data=exchange)
    assert tokens.status_code == 200
    assert (await frontend_client.post(url + "/token", data=exchange)).status_code == 400
    auth = {
        "Authorization": "Bearer " + tokens.json()["access_token"],
        "MCP-Protocol-Version": "2025-11-25",
        "X-Platform-Namespace": wiki_namespace,
    }
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    initial = await frontend_client.get(url + "/connections", headers=headers)
    assert "Ждём первый запрос каталога" in initial.text
    assert tokens.json()["access_token"] not in initial.text
    catalog = await client.post(resource, headers=auth, json=rpc)
    assert catalog.status_code == 200
    other_issuer = "https://localhost" if origin == "https://system.localhost" else "https://system.localhost"
    crossed = await client.post(other_issuer + RESOURCE_PATH, headers=auth, json=rpc)
    assert crossed.status_code == 401 and "tools" not in crossed.text
    assert tokens.json()["scope"] == (SCOPES if proposal else SCOPE)
    if end_session in {"tasks", "documents", "commerce", "evidence"}:
        async def run(name, arguments, *, denied=False):
            response = await client.post(resource, headers=auth, json={
                **rpc, "method": "tools/call", "params": {"name": name, "arguments": arguments},
            })
            assert response.status_code == 200
            body = response.json()
            if denied:
                assert "error" in body or body["result"]["isError"]
                return None
            assert "structuredContent" in body["result"], body["result"].get("content")
            return body["result"]["structuredContent"]

        if end_session == "commerce":
            assert warehouse is not None
            assert "stock_warehouses" not in catalog.text
            await _commerce(
                run, stock_client, shop_client, warehouse, form["target.shop"], unique_id
            )
        elif end_session == "evidence":
            await _verified_evidence(
                run, frontend_client, office_client, networkle_client, rag_client, headers,
                form["target.networkle"], form["target.documents"],
            )
        elif end_session == "tasks":
            _, restricted = await restricted_question(
                di.work_item_service, system_user2_id, unique_id, namespace=wiki_namespace,
            )
            await _assigned_tasks(run, worktracker_client, headers, system_user_id, system_user2_id, restricted.work_item_id)
        else:
            await _document_evidence(run, office_client, rag_client, headers, form["target.documents"], unique_id)
        return
    if end_session == "rag":
        listing = await client.post(resource, headers=auth, json={**rpc, "method": "prompts/list"})
        assert [p["name"] for p in listing.json()["result"]["prompts"]] == ["contract_evidence"]
        params = {"name": "contract_evidence", "arguments": {"question": "Срок отгрузки 417?"}}
        for name in ("contract_compare", "project_handoff", "unlisted"):
            other = await client.post(resource, headers=auth, json={
                **rpc, "method": "prompts/get", "params": {**params, "name": name},
            })
            assert other.json()["error"]["code"] == -32602
            assert knowledge not in other.text and "networkle_memory_recall" not in other.text
        template = await client.post(resource, headers=auth, json={**rpc, "method": "prompts/get", "params": params})
        text = template.json()["result"]["messages"][0]["content"]["text"]
        assert "rag_search" in text and "417" in text
        assert knowledge not in text and "networkle_memory_recall" not in text
        assert (await client.post(other_issuer + RESOURCE_PATH, headers=auth, json={
            **rpc, "method": "prompts/get", "params": params,
        })).status_code == 401
        tools = {item["name"]: item for item in catalog.json()["result"]["tools"]}
        assert set(tools) == {"linnex_help", "rag_search"}
        assert tools["rag_search"]["inputSchema"]["required"] == ["query"]
        schema = tools["rag_search"]["inputSchema"]["properties"]
        assert schema["namespace_id"]["default"] == knowledge
        assert schema["collection_id"]["default"] == "contracts"
        assert schema["namespace_id"]["enum"] == [knowledge]
        assert schema["collection_id"]["enum"] == ["contracts"]
        created = await rag_client.post("/rag/api/v1/namespaces", headers=headers, json={"name": knowledge})
        assert created.status_code == 201
        passage = "Условие договора 417. Отгрузка 12 марта."
        for source in ("contracts", "restricted"):
            ingested = await rag_client.post(
                f"/rag/api/v1/namespaces/{knowledge}/ingest-text", headers=headers,
                json={"document_name": source + ".txt", "text": passage,
                      "metadata": {"collection_id": source, "confidential": "private-tag"}},
            )
            assert ingested.status_code == 200
        args = {"query": passage}
        for change in (
            {}, {"collection_id": "restricted"}, {"namespace_id": "unapproved"},
            {"namespace_id": None}, {"collection_id": ""}, {"filters": {"collection_id": "restricted"}},
        ):
            reply = await client.post(resource, headers=auth, json={
                **rpc, "method": "tools/call", "params": {"name": "rag_search", "arguments": {**args, **change}},
            })
            assert "private-tag" not in reply.text and "restricted.txt" not in reply.text
            if change:
                assert "error" in reply.json() or reply.json()["result"]["isError"]
            else:
                rows = reply.json()["result"]["structuredContent"]["results"]
                assert [hit["document_name"] for hit in rows] == ["contracts.txt"]
                assert passage in rows[0]["content"] and "metadata" not in rows[0]
        async def find_ref(ref):
            return await client.post(resource, headers=auth, json={
                **rpc, "method": "tools/call",
                "params": {"name": "rag_search", "arguments": {**args, "refs": [ref]}},
            })

        selected = {}
        for source in ("contracts", "restricted"):
            content = (passage + " " + source).encode()
            uploaded = await upload_rag_document_bytes(
                rag_client, headers, namespace_id=knowledge, filename=source + "-file.txt",
                content=content, metadata={"collection_id": source},
            )
            file_id = uploaded["file_id"]
            await wait_rag_document_status(rag_client, knowledge, file_id, headers)
            selected[source] = {
                "file_id": file_id, "checksum": compute_content_checksum_sha256(content),
                "page_start": 0, "page_end": 0,
            }
        result = await client.post(resource, headers=auth, json={
            **rpc, "method": "tools/call", "params": {
                "name": "rag_search", "arguments": {**args, "namespace_id": knowledge, "collection_id": "contracts"},
            },
        })
        found = result.json()["result"]["structuredContent"]["results"]
        ref = next(hit["ref"] for hit in found if hit.get("ref"))
        assert ref == selected["contracts"]
        repeated = await find_ref(ref)
        exact = repeated.json()["result"]["structuredContent"]["results"]
        assert [hit["ref"] for hit in exact] == [ref]
        assert passage in exact[0]["content"] and "source_checksum" not in repeated.text
        for other in (selected["restricted"], {**ref, "page_start": 1, "page_end": 1}):
            outside = await find_ref(other)
            assert outside.json()["result"]["structuredContent"]["results"] == []
        stale = await find_ref({**ref, "checksum": "b" * 64})
        assert "error" in stale.json() or stale.json()["result"]["isError"]
        assert passage not in stale.text
        return
    if end_session == "delegation":
        assert child is not None and trunk is not None
        await _verify_delegation(
            di,
            origin,
            tokens.json()["access_token"],
            wiki_namespace,
            child["wiki_page_id"],
            trunk["wiki_page_id"],
        )
        return
    if end_session == "group":
        assert {tool["name"] for tool in catalog.json()["result"]["tools"]} == {
            "linnex_help",
            "wiki_get_page",
            "wiki_get_markdown",
        }
        for tool in catalog.json()["result"]["tools"]:
            if tool["name"].startswith("wiki_"):
                assert tool["inputSchema"]["properties"]["wiki_page_id"]["enum"] == ["one_page"]
        return
    if proposal or end_session in {"mail", "transfer"}:
        available = {tool["name"] for tool in catalog.json()["result"]["tools"]}
        if end_session == "transfer":
            assert available == {"wiki_get_markdown", "linnex_help"}
        elif end_session == "assistant":
            assert available == {
                "linnex_help", "flows_create_assistant", "flows_revise_assistant",
                "flows_inspect", "flows_list", "flows_run_assistant", "action_status"
            }
        elif edit_id:
            assert available == {
                "linnex_help",
                "wiki_get_markdown",
                "wiki_update_markdown",
                "action_status",
            }
        elif end_session == "mail":
            assert available == {
                "linnex_help",
                "mail_get_message",
                "mail_get_thread",
                "mail_search_messages",
            }
        else:
            assert available == {
                "linnex_help",
                "wiki_create_page",
                "action_status",
            } | (
                {
                    "sync_list_messages",
                    "sync_list_threads",
                    "sync_list_thread_messages",
                    "sync_send_message",
                }
                if destination
                else set()
            )
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=origin
        ) as http:
            api_client = PlatformClient(
                PlatformContext("agent", origin, tokens.json()["access_token"], "system"),
                namespace=wiki_namespace,
                http=http,
                timeout=30,
            )
            api = AgentClient(api_client)
            if end_session == "transfer":
                await _verify_page_transfer(
                    api, di, wiki_namespace, create_page, wiki_client, system_user2_id,
                    wiki_client_company2, wiki_client_other_namespace, unique_id,
                )
                return
            if end_session == "assistant":
                await mock_llm_redis([{"type": "text", "content": "Trial completed once"}])
                await _check_assistant(
                    api, frontend_client, client, unique_id, headers, di, origin, tokens.json()["access_token"],
                    params, exchange, auth_token_system_user2,
                )
                calls = await mock_llm_capture()
                assert len(calls) == 1
                assert not calls[0]["tools"]
                messages = json.dumps(calls[0]["messages"])
                assert "Compare income this month." in messages and "Summarize my figures" in messages
                assert "Compare metrics for the last two weeks." not in messages
                return
            if edit_id:
                search = await AgentSession(api_client).call(
                    "linnex_help", {"query": "wiki.update_markdown mail.list_bindings"}
                )
                assert "nextCursor" not in search
                matches = search["matches"]
                assert isinstance(matches, list) and len(matches) == 1
                update = matches[0]
                assert isinstance(update, dict)
                assert isinstance(update["required"], list)
                assert isinstance(update["description"], str)
                assert update["name"] == "wiki_update_markdown"
                assert update["effects"] == ["propose"]
                assert "expected_updated_at" in update["required"]
                assert "review_url" in update["description"]
                await _check_edits(api, frontend_client, wiki_client, edit_id, headers)
                return
            if end_session == "mail":
                await verify_mailbox(api, di, mailbox, system_user_id)
                return
            source = await _read_conversation(api, destination) if destination else "Hello"
            page = await _check_review(
                api,
                frontend_client,
                wiki_client,
                end_session,
                origin,
                headers,
                tokens.json(),
                client_id,
                di.redis_client,
                source,
            )
            if destination:
                await _reply_after_creation(
                    api, destination, sync_client, headers, page, frontend_client, origin
                )
        return
    assert {tool["name"] for tool in catalog.json()["result"]["tools"]} == {
        "linnex_help",
        "calendar_list",
    }
    for name, arguments in (
        ("mail_list_bindings", {}),
        ("linnex_help", {"method": "mail.list_bindings"}),
        ("flows_list", {"limit": 1}),
    ):
        blocked = await client.post(
            resource,
            headers=auth,
            json={**rpc, "method": "tools/call", "params": {"name": name, "arguments": arguments}},
        )
        assert blocked.json()["error"]["code"] == -32602
    if read_only:
        assert "URL для ChatGPT, Claude и других клиентов" in initial.text
        assert initial.text.count(f'data-command="{resource}"') == 1
        link, = re.findall(r'href="vscode:mcp/install\?([^"]+)"', initial.text)
        assert json.loads(unquote(link)) == {"name": "linnex", "type": "http", "url": resource}
        kiro, = re.findall(r'href="(kiro://kiro.mcp/add\?[^"]+)"', initial.text)
        params = parse_qs(urlsplit(unescape(kiro)).query)
        assert params.keys() == {"name", "config"} and params["name"] == ["linnex"]
        assert json.loads(params["config"][0]) == {"url": resource}
        lm_studio, = re.findall(r'href="(lmstudio://add_mcp\?[^"]+)"', initial.text)
        params = parse_qs(urlsplit(unescape(lm_studio)).query)
        assert params.keys() == {"name", "config"} and params["name"] == ["linnex"]
        assert json.loads(base64.b64decode(params["config"][0], validate=True)) == {"url": resource}
        commands = [unescape(raw) for raw in re.findall(r'data-command="([^"]+)"', initial.text)]
        profiles = [json.loads(value) for value in commands if value.startswith("{")]
        server = {"url": resource}
        assert profiles == [
            {"mcpServers": {"linnex": server}},
            {"mcpServers": {"linnex": {"httpUrl": resource}}},
            {"mcp": {"linnex": {**server, "type": "remote"}}},
            {"context_servers": {"linnex": server}},
            {"mcpServers": {"linnex": {**server, "type": "streamableHttp"}}},
        ]
        assert {value for value in commands if not value.startswith("{")} == {
            resource,
            f"copilot mcp add --transport http linnex {resource}",
            f"gemini mcp add --scope user --transport http linnex {resource}",
            f"agy mcp add --type http linnex {resource}",
            f"vibe mcp add linnex --url {resource}",
            f"codex mcp add linnex --url {resource}",
            f"claude mcp add --transport http --scope user linnex {resource} && claude mcp login linnex",
            f"opencode mcp add linnex --url '{resource}?connect=1' && opencode mcp auth linnex --pure",
        }
        for method in ("GET", "DELETE"):
            for headers_for_probe in ({}, auth):
                probe = await client.request(method, resource, headers=headers_for_probe)
                assert probe.status_code == 405 and probe.headers["allow"] == "POST"
                assert "www-authenticate" not in probe.headers
        for bad_origin in ("null", "https://localhost.other.invalid", "http://localhost"):
            probe = await client.get(resource, headers={**auth, "Origin": bad_origin})
            assert probe.status_code == 403
        duplicate = await client.post(
            resource,
            headers=[*auth.items(), ("Origin", origin), ("Origin", origin)],
            json=rpc,
        )
        assert duplicate.status_code == 403
        same_origin = await client.post(resource, headers={**auth, "Origin": origin}, json=rpc)
        assert same_origin.status_code == 200 and "result" in same_origin.json()
        action = {
            "name": "calendar_list",
            "arguments": {"start_at": "2025-02-01T08:00:00Z", "end_at": "2025-02-01T09:00:00Z"},
        }
        executed = await client.post(
            resource, headers=auth, json={**rpc, "method": "tools/call", "params": action}
        )
        assert executed.json()["result"]["structuredContent"]["source"] == "sync"
        await _verify_stateless_mcp(
            client, resource, auth, catalog.json()["result"], action, executed.json()["result"]
        )
        activity = await frontend_client.get(url + "/connections", headers=headers)
        assert "Последний успешный вызов calendar.list" in activity.text
        assert "2025-02-01" not in activity.text
    if end_session == "replay":
        from core.identity.mcp_access import _REQUESTS_PER_MINUTE

        reference = re.search(r'name="grant" value="([^"]+)"', initial.text)
        assert reference
        await asyncio.gather(
            *(di.mcp_access.allow_request(reference[1]) for _ in range(_REQUESTS_PER_MINUTE))
        )
        limited = await client.post(resource, headers=auth, json=rpc)
        assert limited.status_code == 429 and limited.headers["retry-after"] == "60"
    outside = await client.get(origin + "/flows/api/v1/auth/me", headers=auth)
    assert outside.status_code == 401
    other = await client.post(
        resource.replace("localhost", "example.invalid"), headers=auth, json=rpc
    )
    assert other.status_code in {400, 401, 403}
    refresh = {
        "grant_type": "refresh_token",
        "resource": resource,
        "client_id": client_id,
        "refresh_token": tokens.json()["refresh_token"],
    }
    widened = await frontend_client.post(url + "/token", data={**refresh, "scope": SCOPES})
    assert widened.status_code == 400
    fresh = await frontend_client.post(url + "/token", data=refresh)
    assert fresh.status_code == 200 and fresh.json()["refresh_token"] != refresh["refresh_token"]
    settings = await frontend_client.get(url + "/connections", headers=headers)
    assert "Каталог запрошен" in settings.text and f"<bdi>{display_name}</bdi>" in settings.text
    if end_session == "browser":
        grant = re.search(r'name="grant" value="([^"]+)"', settings.text)
        assert grant
        revoked = await frontend_client.post(
            url + "/disconnect", headers=headers, data={"grant": grant[1]}, follow_redirects=False
        )
        assert revoked.status_code == 303
        assert (
            grant[1] not in (await frontend_client.get(url + "/connections", headers=headers)).text
        )
    elif end_session == "replay":
        assert (await frontend_client.post(url + "/token", data=refresh)).status_code == 400
    else:
        revoked = await frontend_client.post(
            url + "/revoke", data={"client_id": client_id, "token": fresh.json()["refresh_token"]}
        )
        assert revoked.status_code == 200
    for issued in [fresh, tokens]:
        expired = await client.post(
            resource,
            headers={**auth, "Authorization": "Bearer " + issued.json()["access_token"]},
            json=rpc,
        )
        assert expired.status_code == 401
        assert PROTECTED_METADATA in expired.headers["www-authenticate"]


@pytest.mark.asyncio
async def test_version_guard_preserves_document_across_history_free_saves(
    wiki_client, create_page, system_user_id
):
    original = "# Notes\n\n[Source](https://example.org/)\n\n**Details**"
    page = await create_page("History", markdown=original)
    path = f"{PAGES_URL}/{page['wiki_page_id']}"

    async def read():
        response = await wiki_client.get(path + "/markdown")
        assert response.status_code == 200
        return response.json()

    start = await read()
    assert start["markdown"] == original
    assert start["updated_at"].endswith("Z")
    # An editor autosaves without creating a revision. It still owns a new version.
    response = await wiki_client.put(
        path + "/content",
        json={"markdown": original + "\n\nMore", "create_revision": False},
    )
    assert response.status_code == 200
    response_content = response.json()["page"]["content"]
    changed = await read()
    assert changed["updated_at"] != start["updated_at"]
    response = await wiki_client.put(
        path + "/content",
        json={"markdown": "Stale", "expected_updated_at": start["updated_at"]},
    )
    assert response.status_code == 409 and await read() == changed
    assert (await wiki_client.get(path + "/revisions")).json()["items"] == []
    saved = await wiki_client.put(
        path + "/content",
        json={"markdown": "    indented  \n", "expected_updated_at": changed["updated_at"]},
    )
    assert saved.status_code == 200
    assert (await read())["markdown"] == "```\nindented  \n```"
    history = (await wiki_client.get(path + "/revisions")).json()["items"]
    assert len(history) == 1 and history[0]["author_user_id"] == system_user_id
    previous = await wiki_client.get(f"{API_PREFIX}/revisions/{history[0]['wiki_revision_id']}")
    assert previous.status_code == 200
    assert previous.json()["text_markdown"] == changed["markdown"]
    assert previous.json()["content"] == response_content


async def _commerce(run, stock, shop, warehouse, shop_id, unique_id):
    product = await _make_product(stock, "MC" + unique_id[:12])
    _ = await _done_inbound(stock, warehouse, product)
    product_id = product["product_id"]
    linked = await shop.post(f"/shop/api/v1/shops/{shop_id}/products", json={
        "product_id": product_id, "name": product["name"], "price_minor": 12500,
    })
    assert linked.status_code == 200, linked.text
    details = await run("shop_store", {})
    assert details["name"] == "Corner " + unique_id and "phone" not in details
    offers = await run("shop_offers", {"shop_id": shop_id, "query": product_id})
    offer, = offers["items"]
    assert offer["price_minor"] == 12500 and offer["product_id"] == product_id
    target = {"warehouse_id": warehouse["warehouse_id"], "product_id": offer["product_id"]}
    levels = await run("stock_availability", {"product_id": offer["product_id"]})
    row, = levels["quants"]
    assert float(row["available_quantity"]) == 1
    assert "value" not in row and "avg_cost" not in row and "transfers" not in levels
    await run("stock_availability", {**target, "warehouse_id": "other"}, denied=True)
    await run("shop_offers", {"shop_id": "other", "query": product_id}, denied=True)
    await run("geo_route", {"origin": {"lat": 100, "lng": 10}}, denied=True)
    addresses = await run("geo_suggest", {"query": "Тверская", "limit": 1})
    assert len(addresses["items"]) <= 1


async def _verified_evidence(run, frontend, office, memory, rag, headers, bank, folder):
    await ensure_memory_namespace(memory, headers, bank)
    index = await enable_catalog_rag_index(office, folder, headers)
    text = "Payment is due in ten days."
    file_id = await upload_txt_document(
        office, headers, catalog_id=folder, title="Payment", content=text.encode(),
        namespace=headers["X-Platform-Namespace"],
    )
    namespace = index["rag_namespace_id"]
    assert isinstance(namespace, str) and namespace
    await wait_rag_document_status(rag, namespace, file_id, headers)
    question = {"mode": "semantic", "query": "Payment"}
    result = (await run("documents_find", question))["items"][0]
    assert not result.get("quote_range")
    hit = (await run("documents_find", {**question, "refs": [result["ref"]]}))["items"][0]
    assert hit["snippet"] == text and hit["quote_range"] == {"start": 0, "end": len(text)}
    selection = {"subject": "Payment", "ref": hit["ref"], **hit["quote_range"]}
    args = {"namespace": bank, "selections": [selection]}
    await run("networkle_memory_import", {"selections": [selection]}, denied=True)
    await run("networkle_memory_import", {**args, "preview_digest": "0" * 64}, denied=True)
    await run("networkle_memory_import", {**args, "namespace": "other"}, denied=True)
    await run("networkle_memory_import", {**args, "selections": [selection, selection]}, denied=True)
    receipt = await run("networkle_memory_import", args)
    assert receipt["status"] == "pending_approval" and text not in str(receipt)
    assert receipt == await run("networkle_memory_import", args)
    browser = _review_headers(headers)
    url = receipt["review_url"]
    review = await frontend.get(url, headers=browser)
    assert review.status_code == 200 and text in review.text and bank in review.text
    assert "preview_digest" not in review.text and hit["ref"]["checksum"] in review.text
    version = re.search(r'name="version" value="([^"]+)"', review.text)
    assert version
    approved = await frontend.post(url, headers=browser, follow_redirects=False, data={
        "version": version[1], "decision": "approve",
    })
    assert approved.status_code == 303, approved.text
    status = await run("action_status", {"pending_action_id": receipt["pending_action_id"]})
    assert status["status"] == "applied" and text not in str(status)
    search = {"namespace": bank, "query": selection["subject"]}
    found = await run("networkle_search_entities", search)
    assert any(hit["entity_id"] == status["result"]["fact_id"] for hit in found["hits"])
    assert all(hit["namespace"] == bank for hit in found["hits"])
    await run("networkle_search_entities", {**search, "namespace": "other"}, denied=True)
    retrieved = await run("networkle_memory_recall", {"query": selection["subject"]})
    assert retrieved["namespaces"] == [bank]
    await run("networkle_memory_recall", {**search, "read_scope": "company"}, denied=True)
    assert any(text in item["content"] for item in retrieved["items"])


async def _assigned_tasks(run, worktracker, headers, actor, other, restricted_id):
    space = headers["X-Platform-Namespace"]
    path = "/worktracker/api/v1/work-items"

    async def create(who, namespace, label):
        result = await worktracker.post(path, headers=headers, json={
            "title": label, "description": label + "-private", "namespace": namespace,
            "assignment": {"assignee_kind": "users", "user_ids": [who]},
        })
        assert result.status_code == 201, result.text
        return result.json()["work_item_id"]

    mine = await create(actor, space, "Delivery")
    theirs = await create(other, space, "Hidden")
    outside = await create(actor, space + "-elsewhere", "Elsewhere")
    visible = await run("worktracker_list", {})
    assert [item["work_item_id"] for item in visible["items"]] == [mine]
    assert "private" not in str(visible) and "assignment" not in str(visible)
    details = await run("worktracker_get", {"work_item_id": mine})
    assert details["description"] == "Delivery-private" and "variables" not in details
    for target in (theirs, outside, restricted_id):
        await run("worktracker_get", {"work_item_id": target}, denied=True)
    await run("worktracker_list", {"assignee_user_id": other}, denied=True)
    changed = await worktracker.post(path + "/" + mine + "/assign", headers=headers, json={
        "assignment": {"assignee_kind": "users", "user_ids": [other]},
    })
    assert changed.status_code == 200
    await run("worktracker_get", {"work_item_id": mine}, denied=True)


async def _document_evidence(run, office, rag, headers, folder, unique_id):
    target = {"catalog_id": folder}
    status = await run("documents_catalog_rag_status", target)
    assert not status["enabled"] and "platform_defaults" not in status
    await run("documents_find", {**target, "mode": "semantic", "query": "terms"}, denied=True)
    index = await enable_catalog_rag_index(office, folder, headers)
    file_id = await upload_txt_document(
        office, headers, catalog_id=folder, title="Shipment-" + unique_id,
        content=b"Shipment due on March 12.", namespace=headers["X-Platform-Namespace"],
    )
    namespace = index["rag_namespace_id"]
    assert isinstance(namespace, str) and namespace
    await wait_rag_document_status(rag, namespace, file_id, headers)
    contents = await run("documents_list_catalog", target)
    assert [item["file_id"] for item in contents["documents"]] == [file_id]
    lexical = await run("documents_find", {**target, "mode": "lexical", "query": "Shipment"})
    assert lexical["mode_used"] == "lexical" and lexical["items"][0]["file_id"] == file_id
    question = {**target, "mode": "semantic", "query": "Shipment due"}
    answer = await run("documents_find", question)
    hit = answer["items"][0]
    assert hit["page"] == 1 and "March 12" in hit["snippet"]
    ref = hit["ref"]
    assert ref["file_id"] == file_id and ref["checksum"]
    assert "path" not in ref and "catalog_ids" not in answer
    exact = await run("documents_find", {**question, "refs": [ref]})
    assert exact["items"][0]["ref"] == ref
    await run("documents_list_catalog", {}, denied=True)
    await run("documents_find", {**question, "catalog_id": "elsewhere"}, denied=True)
    await run("documents_find", {**question, "refs": [{**ref, "path": ["x"]}]}, denied=True)


def _review_headers(headers):
    return {
        "Cookie": "auth_token=" + headers["Authorization"].split()[1],
        "Origin": headers["Origin"],
        "Accept-Language": "en",
    }


async def _pin_assistants(frontend, flows, headers, params, exchange, ref, name, second):
    origin = headers["Origin"]
    url = origin + OAUTH_PATH
    page = await frontend.get(url + "/authorize", headers=headers, params=params)
    assert 'class="assistants"' in page.text
    options = await flows.get(origin + "/flows/api/v1/flows/assistants/choices", headers=headers)
    assert options.status_code == 200 and "no-store" in options.headers["cache-control"]
    choices = {item["flow_id"]: item for item in options.json()["items"]}
    assert choices[ref["flow_id"]] == {**ref, "name": name}
    assert choices[second["flow_id"]] == {**second, "name": name + " B"}
    auth = await _assistant_grant(frontend, headers, page, exchange, [ref, second])
    resource = origin + RESOURCE_PATH
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    tool_id = "company_" + ref["flow_id"]
    public_request = flows.build_request("POST", resource, json=rpc)
    public_request.headers.pop("authorization", None)
    public = await flows.send(public_request)
    assert public.status_code == 200 and "rag_search" in public.text
    assert ref["flow_id"] not in public.text and second["flow_id"] not in public.text and name not in public.text

    async def tools():
        result = await flows.post(resource, headers=auth, json=rpc)
        assert result.status_code == 200
        return {tool["name"]: tool for tool in result.json()["result"]["tools"]}

    catalog = await tools()
    second_id = "company_" + second["flow_id"]
    assert set(catalog) == {tool_id, second_id, "action_status", "linnex_help"}
    help_request = {**rpc, "method": "tools/call"}
    search = await flows.post(resource, headers=auth, json={
        **help_request, "params": {"name": "linnex_help", "arguments": {"query": name}},
    })
    found = search.json()["result"]["structuredContent"]["matches"]
    assert {row["method"]: row["title"] for row in found} == {tool_id: name, second_id: name + " B"}
    for query in ("flows.run_assistant", second_id):
        detail = await flows.post(resource, headers=auth, json={
            **help_request, "params": {"name": "linnex_help", "arguments": {"method": query}},
        })
        if query == second_id:
            assert detail.json()["result"]["structuredContent"]["tool"]["name"] == second_id
        else:
            assert detail.json()["error"]["code"] == -32602
    assert catalog[second_id]["title"] == name + " B"
    assert catalog[tool_id]["title"] == name
    assert set(catalog[tool_id]["inputSchema"]["properties"]) == {"message"}
    guest = await frontend.get(url + "/connections", headers=headers)
    assert ref["version"] in guest.text and "data-audience" in guest.text
    for tool, kwargs in (("flows_run_assistant", ref), (tool_id, ref), (tool_id, {})):
        response = await flows.post(resource, headers=auth, json={
            **rpc, "method": "tools/call",
            "params": {"name": tool, "arguments": {"message": "Pinned trial", **kwargs}},
        })
        if kwargs:
            assert response.json()["error"]["code"] == -32602
        else:
            assert response.json()["result"]["structuredContent"]["status"] == "pending_approval"
    shared = await flows.post(resource, headers=auth, json={
        **help_request, "params": {"name": second_id, "arguments": {"message": "Shared trial"}},
    })
    pending = shared.json()["result"]["structuredContent"]
    review_url = pending["review_url"]
    assert (await frontend.get(review_url, headers=_review_headers(headers))).status_code == 200

    async def verify_removed():
        assert second_id not in await tools()
        review = await frontend.get(review_url, headers=_review_headers(headers))
        assert review.status_code == 410 and "Shared trial" not in review.text
        status = await flows.post(resource, headers=auth, json={
            **help_request,
            "params": {"name": "action_status", "arguments": {"pending_action_id": pending["pending_action_id"]}},
        })
        assert "error" in status.json() or status.json()["result"]["isError"]
        assert "Shared trial" not in status.text

    return tools, verify_removed


async def _check_assistant(api, frontend, flows, unique_id, headers, di, issuer, token, params, exchange, member):
    name = "Analyst " + unique_id
    role = {"name": name, "instructions": "Compare metrics for the last two weeks."}
    for extra in ({"tools": ["shell"]}, {"request_id": unique_id}, {"flow_id": "lara"}):
        with pytest.raises(PlatformCliError):
            await api.flows.create_assistant(**role, **extra)
    proposal = await api.flows.create_assistant(**role)
    assert proposal["status"] == "pending_approval"
    assert proposal == await api.flows.create_assistant(**role)
    browser = _review_headers(headers)

    async def approve(request, *texts, repeat=False, trial=False):
        url = request["review_url"]
        review = await frontend.get(url, headers=browser)
        assert review.status_code == 200
        defaults = ("no tools", "1024", "60") if trial else (role["instructions"], "240")
        assert all(text in review.text for text in (name, *defaults, *texts))
        version = re.search(r'name="version" value="([^"]+)"', review.text)
        assert version
        form = {"version": version[1], "decision": "approve"}
        if repeat:
            first = await frontend.post(url, headers=browser, follow_redirects=False, data=form)
            assert first.status_code == 303
        return await frontend.post(url, headers=browser, follow_redirects=False, data=form)

    assert all(item["name"] != name for item in (await api.flows.list(limit=5))["items"])
    assert (await approve(proposal, repeat=True)).status_code == 303
    receipt = await api.action.status(pending_action_id=proposal["pending_action_id"])
    assert receipt["status"] == "applied"
    ref = receipt["result"]
    assert set(ref) == {"flow_id", "version"} and ref["flow_id"].startswith("agent_")
    second = None
    try:
        graph = await api.flows.inspect(**ref)
        assert graph["entry"] == "main" and len(graph["nodes"]) == 1
        assert set(graph) == {"flow_id", "version", "entry", "nodes"}
        with pytest.raises(PlatformCliError):
            await api.flows.inspect(flow_id=ref["flow_id"], version="obsolete")
        visible = (await api.flows.list(limit=5))["items"]
        assert [row["flow_id"] for row in visible if row["name"] == name] == [ref["flow_id"]]
        extra_role = await flows.post("/flows/api/v1/flows/assistants", headers=headers, json={
            **role, "name": name + " B", "request_id": str(uuid4()),
        })
        assert extra_role.status_code == 200
        second = {key: extra_role.json()[key] for key in ("flow_id", "version")}
        endpoint = "/flows/api/v1/flows/assistants"
        publish = endpoint + "/audience"
        recipient = {**headers, "Authorization": "Bearer " + member}
        restricted = {**second, "group_name": "developers"}
        for path, client_headers, expected in ((publish, recipient, 403), (publish, headers, 400)):
            body = restricted if expected == 403 else {**second, "group_name": "admin"}
            assert (await flows.post(path, headers=client_headers, json=body)).status_code == expected
        manage = endpoint + "/choices?manage=true"
        assert (await flows.get(manage, headers=recipient)).status_code == 403
        groups = (await flows.get(manage, headers=headers)).json()["groups"]
        assert "developers" in groups and "admin" not in groups
        publication = await flows.post(publish, headers=headers, json=restricted)
        assert publication.status_code == 200
        shared = {**second, "publication_id": publication.json()["publication_id"]}
        assert (await flows.post(publish, headers=headers, json=restricted)).status_code == 409
        with pytest.raises(PlatformCliError):
            await api.flows.run_assistant(**shared, message="Unbound")
        tools, verify_removed = await _pin_assistants(frontend, flows, headers, params, exchange, ref, name, shared)
        changed = "Compare income this month."
        with pytest.raises(PlatformCliError):
            await api.flows.revise_assistant(**ref, instructions=changed, preview=False)
        message = "Summarize my figures"
        for extra in ({"context_id": unique_id}, {"request_id": str(uuid4())}, {"tools": ["shell"]}):
            with pytest.raises(PlatformCliError):
                await api.flows.run_assistant(**ref, message=message, **extra)
        stale = await api.flows.run_assistant(**ref, message="Stale input")
        edit = await api.flows.revise_assistant(**ref, instructions=changed)
        competing = await api.flows.revise_assistant(**ref, instructions="Independent edit")
        assert await api.flows.inspect(**ref) == graph
        assert (await approve(edit, changed)).status_code == 303
        assert (await approve(competing, "Independent edit")).status_code == 409
        current = await tools()
        assert "company_" + ref["flow_id"] not in current
        assert "company_" + second["flow_id"] in current and "flows_run_assistant" not in current
        assert (await flows.post(publish, headers=headers, json={**shared, "group_name": None})).status_code == 200
        await verify_removed()
        again = await flows.post(publish, headers=headers, json=restricted)
        assert again.status_code == 200 and again.json()["publication_id"] != shared["publication_id"]
        await verify_removed()
        status = await api.action.status(pending_action_id=edit["pending_action_id"])
        assert status["status"] == "applied"
        saved = status["result"]
        assert saved["flow_id"] == ref["flow_id"] and saved["version"] != ref["version"]
        assert await api.flows.inspect(**saved) == {**graph, **saved}
        with pytest.raises(PlatformCliError):
            await api.flows.inspect(**ref)
        updated = await flows.get("/flows/api/v1/flows/" + ref["flow_id"], headers=headers)
        assert updated.status_code == 200
        assert updated.json()["description"] == changed
        assert updated.json()["variables"]["assistant_identity"]["value"].endswith(changed)
        assert (await approve(stale, "Stale input", trial=True)).status_code == 409
        with pytest.raises(PlatformCliError):
            await api.flows.run_assistant(**ref, message=message)
        pending = await api.flows.run_assistant(**saved, message=message)
        lookup = {"pending_action_id": pending["pending_action_id"]}
        assert pending["status"] == "pending_approval" and "result" not in pending
        assert await api.action.status(**lookup) == pending
        assert (await approve(pending, changed, message, repeat=True, trial=True)).status_code == 303
        async with asyncio.timeout(90):
            while True:
                status = await api.action.status(**lookup)
                assert status["status"] == "applied"
                task = status["result"]
                if task["state"] not in ("submitted", "working"):
                    break
                await asyncio.sleep(0.25)
        assert task == {
            **saved, "state": "completed", "response": "Trial completed once",
            "context_id": task["context_id"], "task_id": task["task_id"],
        }
        assert task["context_id"] and task["task_id"] and task["context_id"] != task["task_id"]
        assert await api.action.status(**lookup) == status
        for key in ("task_id", "context_id", "flow_id", "version"):
            with pytest.raises(PlatformCliError):
                await api.action.status(**lookup, **{key: task[key]})
        actual = await flows.post(
            "/flows/api/v1/" + saved["flow_id"],
            headers={**headers, "A2A-Version": "1.0"},
            json={"jsonrpc": "2.0", "id": "trial", "method": "GetTask", "params": {"id": task["task_id"]}},
        )
        assert actual.json()["result"]["contextId"] == task["context_id"]
        assert actual.json()["result"]["status"]["state"] == "TASK_STATE_COMPLETED"
        assert (await api.flows.inspect(**saved)) == {**graph, **saved}
        claims = await di.mcp_access.claims(token, issuer)
        assert claims
        handle = claims.metadata["mcp_grant"]
        grant = await di.mcp_access.require_grant(handle, issuer)
        await di.mcp_access.disconnect(issuer, grant.company_id, grant.user_id, handle)
        with pytest.raises(PlatformCliError):
            await api.action.status(**lookup)
    finally:
        for selection in (ref, second):
            if selection is not None:
                removed = await flows.delete("/flows/api/v1/flows/" + selection["flow_id"], headers=headers)
                assert removed.status_code in (200, 204)


async def _check_edits(api, frontend, wiki, page_id, headers):
    browser = _review_headers(headers)
    path = f"{PAGES_URL}/{page_id}"
    initial = await api.wiki.get_markdown(wiki_page_id=page_id)
    assert initial["markdown"] == "Original"
    assert initial["updated_at"].endswith("Z")
    selection = {"wiki_page_id": page_id, "expected_updated_at": initial["updated_at"]}
    with pytest.raises(PlatformCliError):
        await api.wiki.update_markdown(wiki_page_id=page_id, markdown="No version")
    with pytest.raises(PlatformCliError):
        await api.wiki.update_markdown(**selection, markdown="   \n")
    for extra in ({"title": "Rename"}, {"create_revision": False}, {"wiki_page_id": "outside"}):
        with pytest.raises(PlatformCliError):
            await api.wiki.update_markdown(**{**selection, **extra}, markdown="Hidden change")

    async def prepare(text):
        proposal = await api.wiki.update_markdown(**selection, markdown=text)
        assert proposal["status"] == "pending_approval"
        card = await frontend.get(proposal["review_url"], headers=browser)
        assert card.status_code == 200 and page_id in card.text and text in card.text
        revision = re.search(r'name="version" value="([^"]+)"', card.text)
        assert revision
        return proposal, revision[1], text

    async def accept(edit):
        proposal, version, _ = edit
        return await frontend.post(
            proposal["review_url"],
            headers=browser,
            follow_redirects=False,
            data={"version": version, "decision": "approve"},
        )

    first, second = await asyncio.gather(prepare("First change"), prepare("Second change"))
    assert await api.wiki.get_markdown(wiki_page_id=page_id) == initial
    responses = await asyncio.gather(accept(first), accept(second))
    assert sorted(response.status_code for response in responses) == [303, 409]
    index = next(i for i, response in enumerate(responses) if response.status_code == 303)
    assert "changed" in responses[1 - index].text
    delivered, key, text = (first, second)[index]
    current = await api.wiki.get_markdown(wiki_page_id=page_id)
    assert current["markdown"] == text
    assert current["updated_at"] != initial["updated_at"]
    assert (await api.action.status(pending_action_id=delivered["pending_action_id"]))[
        "status"
    ] == "applied"
    # Repeat the original owner request after the response was lost.
    response = await wiki.put(
        path + "/content",
        json={
            "request_id": key,
            "expected_updated_at": initial["updated_at"],
            "markdown": text,
        },
    )
    assert response.status_code == 200
    assert await api.wiki.get_markdown(wiki_page_id=page_id) == current
    history = await wiki.get(path + "/revisions")
    assert history.status_code == 200 and len(history.json()["items"]) == 1


async def _check_review(
    api, frontend, wiki, scenario, origin, headers, tokens, client_id, redis, source
):
    browser = {
        "Cookie": "auth_token=" + headers["Authorization"].split()[1],
        "Origin": origin,
    }
    title = "Review " + headers["X-Platform-Namespace"]

    async def pages():
        tree = await wiki.get(PAGES_URL)
        assert tree.status_code == 200
        return [item["wiki_page_id"] for item in tree.json()["items"] if item["title"] == title]

    with pytest.raises(PlatformCliError):
        await api.wiki.create_page(title=title, markdown="")
    with pytest.raises(PlatformCliError):
        await api.wiki.get_markdown(wiki_page_id="arbitrary")

    markdown = source + " <script>removed()</script>"

    async def propose():
        return await api.wiki.create_page(title=title, markdown=markdown)

    pending = await propose()
    assert pending["status"] == "pending_approval" and "result" not in pending
    assert await propose() == pending
    action_id = pending["pending_action_id"]
    url = pending["review_url"]
    assert (
        url
        == origin
        + OAUTH_PATH
        + "/review/"
        + action_id
        + "?namespace="
        + headers["X-Platform-Namespace"]
    )
    assert (
        await frontend.get(url, headers={**browser, "X-Platform-Namespace": "default"})
    ).status_code == 403
    assert await api.action.status(pending_action_id=action_id) == pending
    assert not await pages()
    assert (await frontend.get(url, headers=headers)).status_code == 403
    review = await frontend.get(url, headers=browser)
    assert review.status_code == 200
    assert (
        title in review.text
        and source in review.text
        and "&lt;script&gt;removed()" in review.text
        and "<script>removed()" not in review.text
    )
    version = re.search(r'name="version" value="([^"]+)"', review.text)
    assert version
    form = {"version": version[1], "decision": "approve"}

    async def submit(fields, session=browser):
        return (
            await frontend.post(url, data=fields, headers=session, follow_redirects=False)
        ).status_code

    assert await submit(form, {**browser, "Origin": "https://other.invalid"}) == 403
    assert await submit({**form, "title": "changed"}) == 400
    assert await submit({**form, "version": "changed"}) == 410
    assert not await pages()
    if scenario == "expiry":
        key = ActionEngine._pending_key("system", action_id)
        assert 0 < await redis.ttl(key) <= 600
        # Expire the actual proposal in Redis. The clock and both servers keep running.
        assert await redis.eval("return redis.call('PEXPIRE',KEYS[1],ARGV[1])", 1, key, "1") == 1
        async with asyncio.timeout(5):
            while await redis.exists(key):
                await asyncio.sleep(0.01)
        assert await submit(form) == 410
        replacement = await propose()
        assert replacement["status"] == "pending_approval"
        assert await submit(form) == 410
        assert await submit({**form, "decision": "reject"}) == 410
        assert (await api.action.status(pending_action_id=action_id))[
            "status"
        ] == "pending_approval"
        assert not await pages()
        return
    if scenario == "revoke":
        revoked = await frontend.post(
            origin + OAUTH_PATH + "/revoke",
            data={"client_id": client_id, "token": tokens["refresh_token"]},
        )
        assert revoked.status_code == 200
        assert await submit(form) == 410
        assert not await pages()
        return
    applied = None
    if scenario == "reject":
        assert await submit({**form, "decision": "reject"}) == 303
        assert await submit(form) == 410
        assert (await api.action.status(pending_action_id=action_id))["status"] == "rejected"
        assert not await pages()
    else:
        assert await asyncio.gather(submit(form), submit(form)) == [303, 303]
        applied = await api.action.status(pending_action_id=action_id)
        assert applied["status"] == "applied"
        assert await submit(form) == 303
        assert await propose() == applied
        retry = await wiki.post(
            PAGES_URL,
            json={
                "title": title,
                "markdown": markdown,
                "request_id": version[1],
            },
        )
        assert (
            retry.status_code == 201
            and retry.json()["page"]["wiki_page_id"] == applied["result"]["wiki_page_id"]
        )
        assert await pages() == [applied["result"]["wiki_page_id"]]
    assert 'name="version"' not in (await frontend.get(url, headers=browser)).text
    if scenario == "approve":
        assert applied is not None
        return applied


async def _conversation(sync, headers, namespace):
    channel = await sync.post(
        "/sync/api/v1/channels/",
        headers=headers,
        json={
            "namespace": namespace,
            "type": "topic",
            "name": "Review " + namespace,
            "is_private": True,
        },
    )
    assert channel.status_code == 201
    channel_id = channel.json()["channel_id"]
    root = await sync.post(
        f"/sync/api/v1/channels/{channel_id}/messages",
        headers=headers,
        json={
            "contents": [{"type": "text/plain", "data": {"body": "Review the draft"}, "order": 0}]
        },
    )
    assert root.status_code == 201
    root_id = root.json()["message_id"]
    thread = await sync.post(
        "/sync/api/v1/threads/",
        headers=headers,
        json={"root_message_id": root_id, "title": "Planning"},
    )
    assert thread.status_code == 201
    return {
        "channel_id": channel_id,
        "thread_id": thread.json()["thread_id"],
        "parent_message_id": root_id,
    }


async def _read_conversation(api, destination):
    channel = destination["channel_id"]
    with pytest.raises(PlatformCliError):
        await api.sync.list_messages(channel_id="outside-grant")
    roots = await api.sync.list_messages(channel_id=channel)
    (root,) = roots["items"]
    assert root["text_preview"] == "Review the draft"
    threads = await api.sync.list_threads(channel_id=channel)
    (thread,) = threads["items"]
    assert thread["root_message_id"] == root["message_id"] == destination["parent_message_id"]
    assert thread["thread_id"] == destination["thread_id"]
    return root["text_preview"]


async def _reply_after_creation(api, destination, sync, headers, page, frontend, origin):
    page_id = page["result"]["wiki_page_id"]
    message = f"See /wiki/p/{page_id}"
    browser = {"Cookie": "auth_token=" + headers["Authorization"].split()[1], "Origin": origin}

    async def replies():
        channel, thread = destination["channel_id"], destination["thread_id"]
        response = await sync.get(
            f"/sync/api/v1/channels/{channel}/threads/{thread}/messages", headers=headers
        )
        assert response.status_code == 200
        return [
            item
            for item in response.json()["items"]
            if item["parent_message_id"] == destination["parent_message_id"]
        ]

    for key in ("channel_id", "parent_message_id"):
        with pytest.raises(PlatformCliError):
            await api.sync.send_message(**{**destination, key: "different"}, text=message)
    with pytest.raises(PlatformCliError):
        await api.sync.send_message(**destination, text=message, mentioned_user_ids=["unexpected"])
    # The draft survives a failed reply. Resume only the second action from the first receipt.
    assert await replies() == []
    restored = await api.action.status(pending_action_id=page["pending_action_id"])
    assert restored == page
    proposal = await api.sync.send_message(**destination, text=message)
    assert proposal["status"] == "pending_approval" and await replies() == []
    url = proposal["review_url"]
    review = await frontend.get(url, headers=browser)
    assert review.status_code == 200
    assert (
        message in review.text
        and "Planning" in review.text
        and all(value in review.text for value in destination.values())
    )
    version = re.search(r'name="version" value="([^"]+)"', review.text)
    assert version
    for _ in range(2):
        response = await frontend.post(
            url,
            headers=browser,
            data={"version": version[1], "decision": "approve"},
            follow_redirects=False,
        )
        assert response.status_code == 303
    sent = await api.action.status(pending_action_id=proposal["pending_action_id"])
    assert sent["status"] == "applied"
    retry = await sync.post(
        f"/sync/api/v1/channels/{destination['channel_id']}/messages",
        headers=headers,
        json={
            "thread_id": destination["thread_id"],
            "parent_message_id": destination["parent_message_id"],
            "request_id": version[1],
            "contents": [{"type": "text/plain", "order": 0, "data": {"body": message}}],
        },
    )
    assert retry.status_code == 201 and retry.json()["message_id"] == sent["result"]["message_id"]
    items = await replies()
    assert len(items) == 1 and items[0]["message_id"] == sent["result"]["message_id"]
    assert items[0]["contents"][0]["data"]["body"] == message
    history = await api.sync.list_thread_messages(
        channel_id=destination["channel_id"], thread_id=destination["thread_id"]
    )
    delivered = [
        row
        for row in history["items"]
        if row["parent_message_id"] == destination["parent_message_id"]
    ]
    assert len(delivered) == 1
    assert delivered[0]["message_id"] == sent["result"]["message_id"]
    assert delivered[0]["text_preview"] == message


async def _verify_delegation(di, issuer, token, namespace, page, other):
    claims = await di.mcp_access.claims(token, issuer)
    assert claims
    handle = claims.metadata["mcp_grant"]
    grant = await di.mcp_access.require_grant(handle, issuer)
    name = "wiki.get_markdown"
    request = DelegatedRead(
        operation=name,
        fingerprint=grant.contracts[name],
        request_id=uuid4().hex,
        grant_key=grant_key(handle),
        user_id=grant.user_id,
        company_id=grant.company_id,
        issuer=issuer,
        namespace=namespace,
        trace_id=uuid4().hex,
        expires=int(time()) + 60,
        kwargs={"wiki_page_id": page},
    )
    gateway = di.sandbox_client
    assert "wiki.get_markdown" not in di.platform_domains.handlers
    first = await gateway.read_connected(request)
    assert first["wiki_page_id"] == page
    assert first["markdown"] == "Inside the grant"

    async def denied(command, *statuses):
        with pytest.raises(ServiceClientError) as failure:
            await gateway.read_connected(command)
        assert failure.value.status_code in statuses

    await denied(request, 403, 409)
    for change in (
        {"company_id": "other"},
        {"user_id": "other"},
        {"namespace": "other"},
        {"issuer": "https://another.invalid"},
        {"fingerprint": "0" * 64},
        {"kwargs": {"wiki_page_id": other}},
        {"operation": "wiki.delete_page"},
        {"operation": "calendar.list"},
        {"grant_key": "mcp:oauth:grant:" + "0" * 64},
        {"expires": int(time()) - 1},
    ):
        await denied(request.model_copy(update={"request_id": uuid4().hex, **change}), 403, 409)
    await di.mcp_access.disconnect(issuer, grant.company_id, grant.user_id, handle)
    await denied(request.model_copy(update={"request_id": uuid4().hex}), 403)
    assert await di.mcp_access.claims(token, issuer) is None

async def _verify_page_transfer(
    api, di, namespace, create_page, owner, member_id, other_company, other_space, unique,
):
    """The OAuth connection stays active when inherited Wiki access is lost."""
    title = "Report " + unique
    await seed_namespace_via_repo(di, "company2", namespace)
    external = await create_page(title, markdown="Another company", client=other_company)
    elsewhere = await create_page(title, markdown="Another space", client=other_space)
    original = await create_page("Original " + unique)
    destination = await create_page("Private " + unique)
    child = await create_page(title, markdown="Shared text", parent_page_id=original["wiki_page_id"])
    for page in (original, destination, child):
        restricted = await owner.patch(
            f"{PAGES_URL}/{page['wiki_page_id']}/access/company-visible",
            json={"company_visible": False},
        )
        assert restricted.status_code == 200
    granted = await owner.post(
        f"{PAGES_URL}/{original['wiki_page_id']}/access/members",
        json={"user_id": member_id, "relation": "viewer"},
    )
    assert granted.status_code == 200
    for page in (external, elsewhere):
        with pytest.raises(PlatformCliError):
            await api.wiki.get_markdown(wiki_page_id=page["wiki_page_id"])
    page_id = child["wiki_page_id"]
    assert (await api.wiki.get_markdown(wiki_page_id=page_id))["markdown"] == "Shared text"
    moved = await owner.post(
        f"{PAGES_URL}/{page_id}/move", json={"parent_page_id": destination["wiki_page_id"]},
    )
    assert moved.status_code == 200
    with pytest.raises(PlatformCliError):
        await api.wiki.get_markdown(wiki_page_id=page_id)
    assert (await api.wiki.get_markdown(wiki_page_id=original["wiki_page_id"]))["title"] == original["title"]
