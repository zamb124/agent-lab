"""Production-shaped guest discovery on the same ASGI stack as connected reads."""

import json
from pathlib import Path

import httpx2
import pytest
from starlette.types import ASGIApp

from core.capabilities.catalog import read_definitions, read_kit_tools, read_kits
from core.identity.mcp_access import PROTECTED_METADATA, PROTECTED_ROOT
from core.identity.mcp_clients import (
    AI_CATALOG_PATH,
    RESOURCE_PATH,
    SERVER_CARD_PATH,
    SERVER_CARD_TYPE,
)
from core.integrations.mcp import MCP_PROTOCOL_VERSION
from deploy.scripts.agent_stores import (
    PublicCatalog,
    check_discovery_documents,
    check_published_catalog,
    check_stateless,
)
from scripts.docs.prepare import build_mcp_catalog


@pytest.mark.asyncio
@pytest.mark.parametrize("host", ["localhost", "system.localhost"])
async def test_guest_discovery(
    app: ASGIApp, frontend_client: httpx2.AsyncClient, auth_token_system: str, host: str, tmp_path: Path,
) -> None:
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
        assert response.json()["result"]["capabilities"] == {"tools": {}, "prompts": {}}
        index = await frontend_client.get(origin + AI_CATALOG_PATH)
        assert index.status_code == 200 and index.headers["content-type"] == "application/ai-catalog+json"
        entry, = index.json()["entries"]
        assert entry["identifier"] == f"urn:air:{host}:mcp:linnex"
        assert entry["url"] == origin + SERVER_CARD_PATH
        assert entry["type"] == SERVER_CARD_TYPE
        headers = {"Accept": SERVER_CARD_TYPE, "Origin": "https://viewer.example"}
        card = await frontend_client.get(entry["url"], headers=headers)
        assert card.status_code == 200 and card.headers["content-type"] == SERVER_CARD_TYPE
        well_known = await frontend_client.get(origin + "/.well-known/mcp.json", headers=headers)
        assert well_known.status_code == 200 and well_known.headers["content-type"] == SERVER_CARD_TYPE
        assert well_known.content == card.content and well_known.headers["etag"] == card.headers["etag"]
        for document in (index, card, well_known):
            assert "access-control-allow-credentials" not in document.headers
            assert document.headers["access-control-allow-origin"] == "*"
            assert "set-cookie" not in document.headers and auth_token_system not in document.text
            assert "company_agent_" not in document.text and "headers" not in document.text
            assert "private" not in document.headers["cache-control"]
            validator = document.headers["etag"]
            cached = await frontend_client.get(str(document.url), headers={"If-None-Match": "W/" + validator})
            assert cached.status_code == 304 and not cached.content and cached.headers["etag"] == validator
            head = await frontend_client.head(str(document.url))
            assert head.status_code == 200 and not head.content
            preflight = await frontend_client.options(str(document.url), headers={
                "Origin": "https://viewer.example", "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "If-None-Match",
            })
            assert preflight.status_code == 204 and preflight.headers["access-control-allow-origin"] == "*"
            assert "authorization" not in preflight.headers["access-control-allow-headers"].lower()
            forged = await frontend_client.get(str(document.url), headers={"X-Forwarded-Host": "invalid.example"})
            assert forged.status_code == 400
            missing = await frontend_client.get("https://no-such-mcp-company.localhost" + document.url.path)
            assert missing.status_code == 404
        response_init = response.json()["result"]
        info = response_init["serverInfo"]
        check_discovery_documents(host, index.json(), card.json(), info)
        assert card.json()["remotes"][0]["supportedProtocolVersions"] == ["2026-07-28", MCP_PROTOCOL_VERSION]
        with pytest.raises(SystemExit, match="AI Catalog"):
            check_discovery_documents("other.localhost", index.json(), card.json(), info)
        with pytest.raises(SystemExit, match="Server Card identity"):
            check_discovery_documents(host, index.json(), card.json(), {**info, "version": "0.0.1"})
        notice = await guest.post(RESOURCE_PATH, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert notice.status_code == 202
        listing = {**frame, "method": "tools/list"}
        result = await guest.post(RESOURCE_PATH, json=listing)
        assert result.status_code == 200
        tools = result.json()["result"]["tools"]
        assert {tool["name"] for tool in tools} == {"linnex_help", *read_definitions(public_only=True)}
        assert all(tool["annotations"]["destructiveHint"] is False for tool in tools)
        prompt_list = {**frame, "method": "prompts/list"}
        schema = await guest.post(RESOURCE_PATH, json=prompt_list)
        assert schema.status_code == 200 and schema.headers["cache-control"] == "no-store"
        templates = {row["name"]: row for row in schema.json()["result"]["prompts"]}
        assert set(templates) == set(read_kits())
        for name, names in read_kit_tools().items():
            prompt = templates[name]
            assert prompt["_meta"]["linnex/tools"] == list(names)
            assert prompt["arguments"][0]["required"] is True and prompt["arguments"][0]["name"] == "question"
            assert all(value and not value.startswith("agent_access.") for value in [
                prompt["title"], prompt["description"], prompt["_meta"]["linnex/questionExample"],
            ])
        private = {**frame, "method": "prompts/get", "params": {
            "name": "contract_compare", "arguments": {"question": "Когда отгрузка?"},
        }}
        assert (await guest.post(RESOURCE_PATH, json=private)).status_code == 401
        assert auth_token_system not in schema.text
        for language in ("ru", "en"):
            table = build_mcp_catalog(language, tmp_path)
            catalog = json.loads((tmp_path / "mcp-tools.json").read_text(encoding="utf-8"))
            live = {tool["name"]: tool for tool in tools}
            public = PublicCatalog(live, templates)
            packaged = {"linnex-" + name.replace("_", "-") for name in read_kits()}
            packaged.update("linnex-propose-" + row["name"].replace("_", "-") for row in catalog["proposals"])
            check_published_catalog(catalog, public, language, packaged)
            for absent in ("linnex-contract-compare", "linnex-propose-networkle-memory-import"):
                with pytest.raises(SystemExit, match="Skill coverage"):
                    check_published_catalog(catalog, public, language, packaged - {absent})
            with pytest.raises(SystemExit, match="proposal schema"):
                check_published_catalog({**catalog, "proposals": [{"name": "rag_search"}]}, public, language)
            guide = (tmp_path / "mcp-prompts.md").read_text(encoding="utf-8")
            for kit in catalog["kits"]:
                assert kit["example"]["name"] == kit["id"]
                assert kit["example"]["arguments"]["question"] in guide
                assert kit["description"] in guide and ("#" + kit["id"]) in table
            with pytest.raises(SystemExit, match="prompts/list"):
                check_published_catalog(catalog, PublicCatalog(live, {}), language, set())
            with pytest.raises(SystemExit, match="Skill coverage"):
                check_published_catalog(catalog, public, language, {"missing_kit"})
            with pytest.raises(SystemExit, match="differ"):
                check_published_catalog(catalog, PublicCatalog({**live, "extra": {}}, templates), language, set())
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
        params: dict[str, object] = {"_meta": {
            "io.modelcontextprotocol/protocolVersion": version,
            "io.modelcontextprotocol/clientCapabilities": {},
        }}
        request = {**listing, "params": params}
        modern = []
        for method in ("server/discover", "tools/list", "prompts/list"):
            response = await guest.post(RESOURCE_PATH, json={**request, "method": method},
                headers={"MCP-Protocol-Version": version, "Mcp-Method": method})
            assert response.status_code == 200 and response.json()["result"]["ttlMs"] == 0
            modern.append(response.json()["result"])
        discover, modern_tools, modern_prompts = modern
        baseline = PublicCatalog({tool["name"]: tool for tool in tools}, templates)
        check_stateless(info=response_init, discovery=discover, tools=modern_tools, prompts=modern_prompts, public=baseline)
        with pytest.raises(SystemExit, match="across MCP"):
            check_stateless(response_init, discover, modern_tools, {**modern_prompts, "nextCursor": "more"}, baseline)
        with pytest.raises(SystemExit, match="response metadata"):
            check_stateless(response_init, {**discover, "ttlMs": 60}, modern_tools, modern_prompts, baseline)
        for method, name in (("tools/call", "linnex_help"), ("prompts/get", "contract_compare")):
            guarded = await guest.post(RESOURCE_PATH, json={
                **request, "method": method, "params": {**params, "name": name, "arguments": {}},
            }, headers={"MCP-Protocol-Version": version, "Mcp-Method": method, "Mcp-Name": name})
            assert guarded.status_code == 401 and origin + PROTECTED_METADATA in guarded.headers["www-authenticate"]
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
async def test_prompt_catalog_and_messages(client, auth_token_system):
    headers = {"MCP-Protocol-Version": MCP_PROTOCOL_VERSION, "Authorization": "Bearer " + auth_token_system}
    listing = {"jsonrpc": "2.0", "id": 4, "method": "prompts/list"}
    params = {"_meta": {"linnex/pageSize": 4}}
    ids = []
    while True:
        response = await client.post(RESOURCE_PATH, headers=headers, json={**listing, "params": params})
        result = response.json()["result"]
        assert 1 <= len(result["prompts"]) <= 4
        ids.extend(row["name"] for row in result["prompts"])
        if "nextCursor" not in result:
            break
        params["cursor"] = result["nextCursor"]
    assert ids == sorted(read_kits())
    invalid = await client.post(RESOURCE_PATH, headers=headers, json={
        **listing, "method": "tools/list", "params": params,
    })
    assert invalid.json()["error"]["code"] == -32602
    get = {**listing, "method": "prompts/get"}
    name = "contract_compare"
    for arguments in (None, {}, {"question": ""}, {"question": " "}, {"question": "q" * 2049},
                      {"question": "test", "namespace": "other"}, {"question": ["query"]}):
        bad = await client.post(RESOURCE_PATH, headers=headers, json={
            **get, "params": {"name": name, "arguments": arguments},
        })
        assert bad.json()["error"]["code"] == -32602
    question = "Сроки отгрузки 417?"
    for key, names in read_kit_tools().items():
        body = {"name": key, "arguments": {"question": question}}
        res = await client.post(RESOURCE_PATH, headers=headers, json={**get, "params": body})
        assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
        message, = res.json()["result"]["messages"]
        assert message["role"] == "user" and message["content"]["type"] == "text"
        text = message["content"]["text"]
        assert all(tool in text for tool in names) and text.endswith(question)
        assert "agent_access." not in text and auth_token_system not in text
    version = "2026-07-28"
    meta = {"io.modelcontextprotocol/protocolVersion": version, "io.modelcontextprotocol/clientCapabilities": {}}
    request = {**get, "params": {"name": name, "arguments": {"question": question}, "_meta": meta}}
    modern = {**headers, "MCP-Protocol-Version": version, "Mcp-Method": "prompts/get"}
    for extra in ({}, {"Mcp-Name": "project_handoff"}):
        rejected = await client.post(RESOURCE_PATH, headers={**modern, **extra}, json=request)
        assert rejected.status_code == 400 and rejected.json()["error"]["code"] == -32020
    ok = await client.post(RESOURCE_PATH, headers={**modern, "Mcp-Name": name}, json=request)
    result = ok.json()["result"]
    assert result["resultType"] == "complete" and "rag_search" in result["messages"][0]["content"]["text"]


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
