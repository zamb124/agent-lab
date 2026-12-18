"""An isolated endpoint for proving a file operation did not contact the remote host."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager


@asynccontextmanager
async def untouched_endpoint() -> AsyncGenerator[str]:
    requests = 0

    def on_connection(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal requests
        requests += 1
        writer.close()

    async with await asyncio.start_server(on_connection, "127.0.0.1", 0) as server:
        host = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        yield host
    assert requests == 0
