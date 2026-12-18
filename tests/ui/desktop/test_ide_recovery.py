"""IDE recovery against Flows, real shell, journal, device login and TCP outage."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from tests.ui.desktop.harness import (
    DESKTOP,
    DesktopBridge,
    open_workspace_chat_window,
    queue_responses,
)
from tests.ui.desktop.proxy import TcpProxy, target_of
from tests.ui.e2e_worker import ui_e2e_test_scope


async def _agent(
    home: Path,
    cwd: Path,
    proxy: TcpProxy,
    flow: str,
    *,
    recover: bool = False,
) -> str:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().endswith("_PROXY") and key not in ("LINNEX_API_KEY", "LINNEX_HOST")
    }
    env.update(
        NO_PROXY="*",
        LINNEX_CONFIG_DIR=str(home / "config"),
        LINNEX_CREDENTIALS_FILE=str(home / "credentials.json"),
    )
    binary = (
        DESKTOP / "target" / "debug" / ("linnex-agent.exe" if os.name == "nt" else "linnex-agent")
    )
    process = await asyncio.create_subprocess_exec(
        str(binary),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        env=env,
    )
    reader, writer = process.stdout, process.stdin
    assert reader is not None and writer is not None
    updates: list[str] = []
    approved = False

    async def call(number: int, method: str, params: JsonObject) -> JsonObject:
        nonlocal approved
        writer.write(
            json.dumps(
                {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
            ).encode()
            + b"\n"
        )
        await writer.drain()
        while True:
            line = await asyncio.wait_for(reader.readline(), 70)
            assert line, updates
            frame = parse_json_object(line, "ACP reply")
            if frame.get("method") == "session/request_permission":
                assert not recover and not approved, "unexpected approval during recovery"
                approved = True
                proxy.break_network()
                writer.write(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": frame["id"],
                            "result": {
                                "outcome": {"outcome": "selected", "optionId": "allow_once"}
                            },
                        }
                    ).encode()
                    + b"\n"
                )
                await writer.drain()
            elif "method" in frame:
                updates.append(line.decode())
            elif frame.get("id") == number:
                assert "error" not in frame, frame.get("error")
                return require_json_object(frame["result"], method)

    try:
        _ = await call(1, "initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        if not recover:
            session = await call(2, "session/new", {"cwd": str(cwd), "mcpServers": []})
            for number, text in enumerate((f"/agent {flow}", "run the workspace command"), 3):
                _ = await call(
                    number,
                    "session/prompt",
                    {
                        "sessionId": session["sessionId"],
                        "prompt": [{"type": "text", "text": text}],
                    },
                )
            assert approved, "".join(updates)[-1500:]
        else:
            listed = await call(2, "session/list", {"cwd": str(cwd)})
            [entry] = require_json_array(listed["sessions"], "IDE history")
            session_id = require_json_object(entry, "session")["sessionId"]
            assert isinstance(session_id, str) and session_id.startswith(flow + ":")
            _ = await call(
                3, "session/load", {"cwd": str(cwd), "mcpServers": [], "sessionId": session_id}
            )
        return "".join(updates)
    finally:
        writer.close()
        if process.returncode is None:
            process.kill()
        _ = await process.wait()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
async def test_ide_history_recovers_offline_result(
    desktop: DesktopBridge, tmp_path: Path, unique_id: str
) -> None:
    build = await asyncio.create_subprocess_exec(
        "cargo", "build", "--locked", "-p", "linnex-agent", cwd=DESKTOP
    )
    assert await build.wait() == 0
    # Stop before login so no outstanding dispatch reply can race list_agents.
    await desktop.stop_dispatch_pump()
    _ = await open_workspace_chat_window(desktop)
    agents = await desktop.driver.call({"op": "list_agents"})
    assert isinstance(agents, list)
    flow = next(
        str(item["flow_id"])
        for item in agents
        if isinstance(item, dict) and "workspace" in str(item["flow_id"])
    )
    answer = f"recovered-{unique_id}"
    await queue_responses(
        [
            {
                "type": "tool_call",
                "tool": "local_shell",
                "args": {"command": "echo once >> marker.txt", "timeout_seconds": 10},
            },
            {"type": "text", "content": answer},
        ]
    )
    proxy = TcpProxy(test_scope=ui_e2e_test_scope())
    try:
        desktop.rewrite_credentials_host(await proxy.start(*target_of(desktop.host)))
        first = await _agent(tmp_path, desktop.workspace, proxy, flow)
        marker = desktop.workspace / "marker.txt"
        assert marker.exists() and answer not in first, first
        once = marker.read_bytes()
        assert once
        proxy.heal_network()
        original = desktop.workspace.rename(tmp_path / "original-workspace")
        try:
            desktop.workspace.mkdir()
            rejected = await _agent(tmp_path, desktop.workspace, proxy, flow, recover=True)
            assert answer not in rejected and not marker.exists(), rejected
        finally:
            desktop.workspace.rmdir()
            _ = original.rename(desktop.workspace)
        restored = await _agent(tmp_path, desktop.workspace, proxy, flow, recover=True)
        assert answer in restored, restored
        assert marker.read_bytes() == once
    finally:
        desktop.rewrite_credentials_host(desktop.host)
        await proxy.close()
