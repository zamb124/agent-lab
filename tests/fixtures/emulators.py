"""A worker owns one HTTP listener. A test owns its routes and in-memory stores."""

import asyncio
from collections.abc import AsyncIterator, Callable, Generator, Mapping
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from uuid import uuid4

import pytest_asyncio
from fastapi import FastAPI
from granian.constants import Interfaces
from granian.server.embed import Server as GranianEmbedServer
from starlette.routing import Mount
from starlette.types import ASGIApp, Receive, Scope, Send


@dataclass(frozen=True, slots=True)
class EmulatorServer:
    app: FastAPI
    origin: str

    @contextmanager
    def serve(self, app: ASGIApp, *, strip_prefix: bool = False) -> Generator[str]:
        # A late callback must never reach a later test's store.
        prefix = f"/{uuid4().hex}"

        def unmount(fields: Mapping[str, object]) -> Scope:
            # Service middleware matches absolute paths before Starlette applies root_path.
            path, raw = fields["path"], fields["raw_path"]
            assert isinstance(path, str) and isinstance(raw, bytes)
            return {
                **fields, "path": path.removeprefix(prefix),
                "raw_path": raw.removeprefix(prefix.encode()), "root_path": "",
            }

        async def at_root(scope: Scope, receive: Receive, send: Send) -> None:
            await app(unmount(scope), receive, send)

        route = Mount(prefix, app=at_root if strip_prefix else app)
        self.app.router.routes.append(route)
        try:
            yield self.origin + prefix
        finally:
            self.app.router.routes.remove(route)


@asynccontextmanager
async def serve_http(app: ASGIApp, port: int, *, lifespan: bool = True) -> AsyncIterator[str]:
    """Run a loopback ASGI endpoint. Only a newly created app owns its lifespan."""
    host = "127.0.0.1"
    interface = Interfaces.ASGI if lifespan else Interfaces.ASGINL
    server = GranianEmbedServer(app, interface=interface, address=host, port=port)
    task = asyncio.create_task(server.serve())
    try:
        async with asyncio.timeout(5):
            while not task.done():
                try:
                    _, writer = await asyncio.open_connection(host, port)
                except OSError:
                    await asyncio.sleep(0.05)
                    continue
                writer.close()
                await writer.wait_closed()
                break
        if task.done():
            raise RuntimeError("Emulator server stopped before readiness")
        yield f"http://{host}:{port}"
    finally:
        server.stop()
        await task


@pytest_asyncio.fixture(scope="session")
async def emulator_server(unused_tcp_port_factory: Callable[[], int]) -> AsyncIterator[EmulatorServer]:
    app = FastAPI()
    async with serve_http(app, unused_tcp_port_factory()) as origin:
        yield EmulatorServer(app, origin)
