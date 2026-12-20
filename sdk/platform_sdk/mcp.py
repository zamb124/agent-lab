"""Stateless MCP for the authenticated company of a PlatformClient."""

from __future__ import annotations

from uuid import uuid4

from pydantic import BaseModel, Field

from platform_sdk._transport import MCP_PROTOCOL_VERSION, RESOURCE_PATH
from platform_sdk.errors import EXIT_INVALID, PlatformCliError, parse
from platform_sdk.http import PlatformClient
from platform_sdk.json_types import JsonObject


class _Error(BaseModel):
    code: int
    message: str


class _Reply(BaseModel):
    jsonrpc: str
    id: str
    result: JsonObject | None = None
    error: _Error | None = None


class Tool(BaseModel):
    name: str
    description: str
    input_schema: JsonObject = Field(alias="inputSchema")
    meta: dict[str, str] = Field(alias="_meta", default_factory=dict)


class _ToolPage(BaseModel):
    tools: list[Tool]
    next_cursor: str | None = Field(alias="nextCursor", default=None)


class _Result(BaseModel):
    structured: JsonObject | None = Field(alias="structuredContent", default=None)
    failed: bool = Field(alias="isError", default=False)
    meta: JsonObject = Field(alias="_meta", default_factory=dict)
    content: list[JsonObject] = Field(default_factory=list)


def _invalid(detail: str) -> PlatformCliError:
    return PlatformCliError(error_code="mcp_invalid", error_detail=detail, exit_code=EXIT_INVALID)


class AgentSession:
    def __init__(self, client: PlatformClient) -> None:
        self._client: PlatformClient = client
        self._initialized: bool = False

    async def _rpc(self, method: str, params: JsonObject, *, notify: bool = False) -> JsonObject:
        frame: JsonObject = {"jsonrpc": "2.0", "method": method, "params": params}
        request_id = uuid4().hex
        if not notify:
            frame["id"] = request_id
        raw = await self._client.request(
            "POST",
            RESOURCE_PATH,
            json_body=frame,
            headers={
                "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
                "Accept": "application/json, text/event-stream",
            },
        )
        if notify:
            return {}
        reply = parse(_Reply, raw, method)
        if reply.id != request_id or reply.jsonrpc != "2.0":
            raise _invalid("Mismatched JSON-RPC response")
        if reply.error is not None:
            raise _invalid(reply.error.message)
        if reply.result is None:
            raise _invalid("Missing JSON-RPC result")
        return reply.result

    async def _connect(self) -> None:
        if self._initialized:
            return
        info = await self._rpc(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "platform-sdk", "version": "0.1.0"},
            },
        )
        if info.get("protocolVersion") != MCP_PROTOCOL_VERSION:
            raise _invalid("Unsupported MCP version")
        _ = await self._rpc("notifications/initialized", {}, notify=True)
        self._initialized = True

    async def tools(self) -> list[Tool]:
        await self._connect()
        tools: list[Tool] = []
        seen: set[str] = set()
        params: JsonObject = {}
        while True:
            page = parse(_ToolPage, await self._rpc("tools/list", params), "tools/list")
            tools.extend(page.tools)
            if page.next_cursor is None:
                return tools
            if page.next_cursor in seen:
                raise _invalid("Repeated tool cursor")
            seen.add(page.next_cursor)
            params = {"cursor": page.next_cursor}

    async def call(self, name: str, arguments: JsonObject) -> JsonObject:
        await self._connect()
        reply = await self._rpc("tools/call", {"name": name, "arguments": arguments})
        result = parse(_Result, reply, name)
        if result.failed:
            code = result.meta.get("linnex/error")
            message = result.content[0].get("text") if result.content else None
            raise PlatformCliError(
                error_code=code if isinstance(code, str) else "action_unavailable",
                error_detail=f"{name} — {message}" if isinstance(message, str) else name,
                exit_code=EXIT_INVALID,
            )
        if result.structured is None:
            raise _invalid(f"No structured result for {name}")
        return result.structured
