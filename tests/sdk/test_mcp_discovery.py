"""Production-shaped guest discovery on the same ASGI stack as connected reads."""

import json

import httpx2
import pytest

from core.capabilities.catalog import read_definitions, read_kits
from core.identity.mcp_access import PROTECTED_METADATA, PROTECTED_ROOT
from core.identity.mcp_clients import RESOURCE_PATH
from core.integrations.mcp import MCP_PROTOCOL_VERSION
from deploy.scripts.agent_stores import check_published_catalog
from scripts.docs.prepare import build_mcp_catalog


@pytest.mark.asyncio
@pytest.mark.parametrize("host", ["localhost", "system.localhost"])
async def test_guest_discovery(app, frontend_client, auth_token_system, host, tmp_path):
    origin = "https://" + host
    assert RESOURCE_PATH == "/mcp"
    metadata = await frontend_client.get(origin + PROTECTED_METADATA)
    assert metadata.json()["resource"] == origin + RESOURCE_PATH
    assert (await frontend_client.get(origin + PROTECTED_ROOT)).json() == metadata.json()
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url=origin
    ) as guest:
        frame = {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
        response = await guest.post(RESOURCE_PATH, json=frame)
        assert response.status_code == 200 and response.json()["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
        assert response.headers["cache-control"] == "no-store"
        assert "max-age" in response.headers["strict-transport-security"]
        notice = await guest.post(RESOURCE_PATH, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert notice.status_code == 202
        listing = {**frame, "method": "tools/list"}
        result = await guest.post(RESOURCE_PATH, json=listing)
        assert result.status_code == 200
        tools = result.json()["result"]["tools"]
        assert {tool["name"] for tool in tools} == {"linnex_help", *read_definitions(public_only=True)}
        assert all(tool["annotations"]["destructiveHint"] is False for tool in tools)
        for language in ("ru", "en"):
            table = build_mcp_catalog(language, tmp_path)
            catalog = json.loads((tmp_path / "mcp-tools.json").read_text(encoding="utf-8"))
            live = {tool["name"]: tool for tool in tools}
            check_published_catalog(catalog, live, language, set(read_kits()))
            with pytest.raises(SystemExit, match="Unpublished"):
                check_published_catalog(catalog, live, language, {"missing_kit"})
            with pytest.raises(SystemExit, match="differ"):
                check_published_catalog(catalog, {**live, "extra": {}}, language, set())
            assert catalog["authRequiredForCalls"] is True
            assert catalog["registry"]["name"] == "io.linnex/linnex"
            assert catalog["registry"]["url"].endswith("/io.linnex%2Flinnex/versions/latest")
            assert catalog["pluginRepository"] == "https://github.com/zamb124/linnex-plugins"
            assert {kit["id"] for kit in catalog["kits"]} == set(read_kits())
            presets = [frozenset(kit["tools"]) for kit in catalog["kits"]]
            assert len(presets) == len(set(presets))
            assert set().union(*presets) == set(live) - {"linnex_help"}
            assert {row["name"]: row["inputSchema"] for row in catalog["reads"]} == {
                tool["name"]: tool["inputSchema"] for tool in tools if tool["name"] != "linnex_help"
            }
            assert all(row["title"] in table for row in catalog["reads"])
            assert all("inputSchema" not in row for row in catalog["proposals"])
        assert {"networkle_memory_recall", "rag_search", "wiki_search", "flows_list"} <= {tool["name"] for tool in tools}
        assert all(tool["annotations"]["readOnlyHint"] and tool["inputSchema"]["type"] == "object" for tool in tools)
        assert not any(key in result.text for key in ["wiki_create_page", "sync_send_message", "networkle_memory_retain", "action_status", auth_token_system])
        version = "2026-07-28"
        request = {**listing, "params": {"_meta": {
            "io.modelcontextprotocol/protocolVersion": version,
            "io.modelcontextprotocol/clientCapabilities": {},
        }}}
        for method in ("server/discover", "tools/list"):
            response = await guest.post(RESOURCE_PATH, json={**request, "method": method},
                headers={"MCP-Protocol-Version": version, "Mcp-Method": method})
            assert response.status_code == 200 and response.json()["result"]["ttlMs"] == 0
        for name in ("linnex_help", "unknown", "networkle_memory_recall", "rag_search", "sync_send_message"):
            response = await guest.post(RESOURCE_PATH, json={**frame, "method": "tools/call", "params": {"name": name}})
            assert response.status_code == 401
            assert origin + PROTECTED_METADATA in response.headers["www-authenticate"]
            assert response.headers["cache-control"] == "no-store"
        forced = await guest.post(RESOURCE_PATH + "?connect=1", json=frame)
        assert forced.status_code == 401 and origin + PROTECTED_METADATA in forced.headers["www-authenticate"]
        cookie = await guest.post(
            RESOURCE_PATH, headers={"Cookie": "auth_token=" + auth_token_system},
            json={**frame, "method": "tools/call", "params": {"name": "linnex_help"}},
        )
        assert cookie.status_code == 401
        headers = {"X-Forwarded-Host": "other.invalid"}
        assert (await guest.post(RESOURCE_PATH, headers=headers, json=frame)).status_code == 400
        for auth in ("Basic abc", "Bearer mca_expired"):
            denied = await guest.post(RESOURCE_PATH, json=listing, headers={"Authorization": auth})
            assert denied.status_code == 401 and "tools" not in denied.text
        headers = {"origin": origin, "access-control-request-method": "POST",
                   "access-control-request-headers": "Authorization, MCP-Protocol-Version, Content-Type"}
        assert (await guest.options(RESOURCE_PATH, headers=headers)).status_code == 204
        headers["origin"] = "https://unrelated.invalid"
        assert (await guest.options(RESOURCE_PATH, headers=headers)).status_code == 403
        assert (await guest.post(RESOURCE_PATH, headers=headers, json=frame)).status_code == 403
        assert (await guest.get(RESOURCE_PATH)).status_code == 405
        assert (await guest.post(RESOURCE_PATH, content=json.dumps(frame))).status_code == 415
        for body in (
            b'{"method":"initialize","id":1}',
            b'{"jsonrpc":"2.0","method":"ping","id":true}',
            b'{"jsonrpc":"2.0","method":"ping","method":"tools/list","id":1}',
            b'{"jsonrpc":"2.0","method":"ping","id":1,"params":{"x":NaN}}',
            b'[{}]', b'\xff',
        ):
            invalid = await guest.post(RESOURCE_PATH, content=body, headers={"Content-Type": "application/json"})
            assert invalid.status_code == 400
        too_big = await guest.post(
            RESOURCE_PATH, content=b" " * (1024 * 1024 + 1), headers={"Content-Type": "application/json"}
        )
        assert too_big.status_code == 413
        duplicate = await guest.post(
            RESOURCE_PATH, json=frame,
            headers=[("Authorization", "Bearer " + auth_token_system), ("Authorization", "Bearer invalid")],
        )
        assert duplicate.status_code == 401
        wrong = await guest.post("https://no-such-mcp-company.localhost/mcp", json=frame)
        assert wrong.status_code == 404


@pytest.mark.asyncio
async def test_bound_collection_and_projection(di):
    browse = di.platform_domains.connected["documents_list_catalog"].restricted("folder")
    assert browse is not None
    scoped = browse.definition.input_schema
    assert scoped["required"] == ["catalog_id"]
    assert scoped["properties"]["catalog_id"]["enum"] == ["folder"]
    assert "default" not in scoped["properties"]["catalog_id"]
    with pytest.raises(PermissionError):
        await browse.call({})
    rag = di.platform_domains.connected["rag_search"]
    assert rag.api_key_scope == "rag:read"
    collection = rag.restricted("sales/contracts")
    assert collection is not None
    assert collection.definition.input_schema["required"] == ["query"]
    assert set(rag.definition.input_schema["required"]) == {"namespace_id", "collection_id", "query"}
    schema = collection.definition.input_schema["properties"]
    assert set(schema) == {"namespace_id", "collection_id", "query", "limit", "refs"}
    assert schema["collection_id"]["enum"] == ["contracts"]
    assert schema["namespace_id"]["enum"] == ["sales"]
    args = {"namespace_id": "sales", "collection_id": "contracts", "query": "Delivery date?"}
    for change in ({"collection_id": "other"}, {"namespace_id": "other"}, {"namespace_id": None}):
        with pytest.raises(PermissionError):
            await collection.call({**args, **change})
    ref = {"file_id": "id", "checksum": "version", "page_start": 1, "page_end": 1}
    for change in (
        {"collection_id": ""}, {"filters": {}}, {"provider": "other"}, {"refs": []}, {"limit": 11},
        {"refs": [ref] * 11}, {"refs": [{**ref, "page_start": 2}]},
        {"refs": [{**ref, "page_end": -1}]}, {"refs": [{**ref, "page_end": True}]},
        {"refs": [{**ref, "path": ["x"]}]}, {"refs": [{**ref, "ocr_id": "a" * 64}]},
        {"refs": [{**ref, "checksum": ""}]}, {"refs": [{"file_id": "id"}]},
    ):
        with pytest.raises(ValueError):
            await collection.call({**args, **change})
    assert "enum" not in rag.definition.input_schema["properties"]["collection_id"]
