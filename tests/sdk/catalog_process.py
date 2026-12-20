"""Real Flows process with an additional owner declaration, isolated from the main app."""

import asyncio
import json
import os
import socket
import sys

import uvicorn


async def verify() -> None:
    if os.environ.get("TESTING") != "true":
        raise RuntimeError("This scenario requires the test stack")
    from core.capabilities.calendar_capabilities import (
        CALENDAR,
        MeetingSchedule,
        MeetingWindow,
        _schedule,
    )

    CALENDAR.declare(
        "pilot_window",
        "Pilot",
        "Read an interval in the test company.",
        MeetingWindow,
        _schedule,
        response=MeetingSchedule,
        effects=("read",),
        connected=True,
    )
    from platform_sdk.context_store import PlatformContext
    from platform_sdk.http import PlatformClient
    from platform_sdk.mcp import AgentSession

    from apps.flows.main import app
    from apps.flows.tools.builtin_catalog import builtin_tools
    from scripts.build.capabilities import catalog_snapshot

    assert builtin_tools()["calendar_pilot_window"].parameters_model is MeetingWindow
    for path, data in catalog_snapshot().items():
        if path.name in {"actions.py", "actions.ts", "capabilities.json"}:
            assert "calendar_pilot_window" in data
    token = sys.stdin.readline().strip()
    with socket.socket() as endpoint:
        endpoint.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{endpoint.getsockname()[1]}"
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                lifespan="on",
                access_log=False,
                log_config=None,
                proxy_headers=False,
                ws="none",
            )
        )
        task = asyncio.create_task(server.serve(sockets=[endpoint]))
        transport = PlatformClient(PlatformContext("pilot", base, token, "system"), timeout=45)
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Flows startup failed")
                await asyncio.sleep(0.05)
            session = AgentSession(transport)
            assert "calendar_pilot_window" in {tool.name for tool in await session.tools()}
            help_page = await session.call("linnex_help", {"method": "calendar.pilot_window"})
            assert help_page["cli"] == "platform calendar pilot-window"

            async def run_cli(*args: str) -> bytes:
                cli = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-m",
                    "platform_sdk.cli",
                    *args,
                    stdout=asyncio.subprocess.PIPE,
                    env={
                        "PATH": os.environ["PATH"],
                        "NO_PROXY": "*",
                        "PLATFORM_HOST": base,
                        "PLATFORM_API_KEY": token,
                    },
                )
                output, _ = await cli.communicate()
                assert cli.returncode == 0
                return output

            query = "calendar mail wiki sync flows"
            matches = await session.call("linnex_help", {"query": query})
            assert json.loads(await run_cli("help", query)) == matches
            cursor = matches["nextCursor"]
            assert isinstance(cursor, str)
            following = await session.call("linnex_help", {"query": query, "cursor": cursor})
            assert json.loads(await run_cli("help", query, "--cursor", cursor)) == following
            await run_cli(
                "calendar",
                "pilot-window",
                "--start-at",
                "2025-02-01T08:00:00Z",
                "--end-at",
                "2025-02-01T09:00:00Z",
            )
        finally:
            await transport.close()
            server.should_exit = True
            await task


if __name__ == "__main__":
    asyncio.run(verify())
