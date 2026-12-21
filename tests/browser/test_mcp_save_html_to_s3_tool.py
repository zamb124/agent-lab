"""Real Browser MCP, object storage and a signed platform identity."""

from urllib.parse import urlparse

import pytest

from apps.flows.src.services.mcp_client import MCPClient
from apps.flows.src.services.mcp_defaults import build_default_mcp_servers
from core.context import require_active_company
from core.files.create_spec import FileSourceKind
from core.files.models import FileRecord
from core.types import JsonObject, parse_json_object
from tests.core.files.corpus.e2e_helpers import bind_persisted_user


@pytest.mark.network
@pytest.mark.e2e
@pytest.mark.asyncio
@pytest.mark.timeout(180, func_only=True)
async def test_tool_call_save_html_to_s3_returns_s3_path_and_links(system_user_id: str) -> None:
    bind_persisted_user(system_user_id)
    company_id = require_active_company().company_id
    config = next(s for s in build_default_mcp_servers() if s.server_id == "browser")
    client = await MCPClient.open(
        config, variables={"company_id": "forged-company", "user_id": "forged-user"},
    )

    async def call(name: str, arguments: JsonObject) -> JsonObject:
        result = await client.call_tool(name, arguments)
        assert not result.is_error, result.get_text()
        return parse_json_object(result.get_text(), name)

    created = await call("browser_create_session", {
        "page_mode": "crawl", "context": {"page_mode": "crawl"}, "timeout_ms": 120_000,
    })
    session = created["session_id"]
    assert isinstance(session, str) and session
    try:
        _ = await call("browser_navigate", {
            "session_id": session, "url": "https://linnex.io/blog/ai-agent-code",
            "wait_policy": "domcontentloaded", "navigation_timeout_ms": 30_000,
        })
        saved = await call("browser_save_html_to_s3", {
            "session_id": session, "max_markdown_chars": 8, "links_limit": 1,
        })
    finally:
        closed = await client.call_tool("browser_close_session", {"session_id": session})
        assert not closed.is_error, closed.get_text()

    file_id = saved["file_id"]
    assert isinstance(file_id, str)
    record = await FileRecord.get(file_id)
    assert record is not None and record.company_id == company_id
    assert record.source_kind == FileSourceKind.BROWSER_ARTIFACT and not record.is_public
    assert record.file_size > 0 and saved["s3_path"] == f"s3://{record.storage_id}/{record.s3_key}"
    links = saved["links"]
    assert isinstance(links, list) and len(links) == 1
    assert isinstance(links[0], str) and urlparse(links[0]).scheme == "https"
    preview = saved["markdown"]
    assert isinstance(preview, dict) and preview["truncated"] is True
    assert isinstance(preview["text"], str) and len(preview["text"]) <= 8
    assert isinstance(preview["original_chars"], int) and preview["original_chars"] > 8
