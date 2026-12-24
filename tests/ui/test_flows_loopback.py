"""Tenant routing and teardown must survive a DNS outage on the test host."""

from urllib.parse import urlsplit

from aiohttp import web

from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.ui.browser_auth import AUTH_TOKEN_COOKIE
from tests.ui.e2e.flows_e2e_helpers import flows_api_delete_flow, flows_loopback
from tests.ui.e2e.mobile_session import native_flows_client
from tests.ui.e2e_worker import bind_ui_scope


async def test_native_flow_and_cleanup_keep_tenant_and_cookie(unique_id: str) -> None:
    seen: list[tuple[str, str, str]] = []

    async def record(request: web.Request) -> web.Response:
        seen.append((request.method, request.host, request.cookies[AUTH_TOKEN_COOKIE]))
        return web.Response()

    app = web.Application()
    path = f"/flows/api/v1/flows/{unique_id}"
    _ = app.router.add_get(path, record)
    _ = app.router.add_delete(path, record)
    async with ephemeral_web_server(app) as base:
        host = f"ui-{unique_id}.lvh.me:{urlsplit(base).port}"
        origin = f"http://{host}"
        assert flows_loopback(origin) == (base, {"Host": host})
        with bind_ui_scope(network=False):
            async with native_flows_client(origin, unique_id) as client, client.get(path) as response:
                assert response.status == 200
            await flows_api_delete_flow(origin, unique_id, unique_id)
    assert seen == [("GET", host, unique_id), ("DELETE", host, unique_id)]


def test_loopback_is_limited_to_local_http_origins() -> None:
    for origin in ("https://tenant.lvh.me:9001", "http://notlvh.me:9001", "http://lvh.me.invalid:9001"):
        assert flows_loopback(origin) == (origin, {})


async def test_concurrent_requests_keep_their_own_attempt(platform_test_scope: str) -> None:
    import asyncio
    from contextvars import Context

    import httpx2

    from core.test_scope import TEST_SCOPE_HEADER, resolve_test_scope
    from tests.ui.e2e_worker import ui_e2e_test_scope

    release = asyncio.Event()
    url = "http://localhost/"
    async with httpx2.AsyncClient() as client, asyncio.TaskGroup() as jobs:
        async def send() -> str:
            _ = await release.wait()
            assert resolve_test_scope() == ui_e2e_test_scope()
            return client.build_request("GET", url).headers[TEST_SCOPE_HEADER]

        with bind_ui_scope(network=False) as first:
            background = jobs.create_task(send())
        with bind_ui_scope(network=False) as second:
            assert first != second
            foreground = jobs.create_task(send())
            release.set()
            assert await background == first
            assert await foreground == second
            with httpx2.Client() as sync:
                assert sync.build_request("GET", url).headers[TEST_SCOPE_HEADER] == second
                explicit = sync.build_request("GET", url, headers={TEST_SCOPE_HEADER: first})
                assert explicit.headers[TEST_SCOPE_HEADER] == first
        assert resolve_test_scope() == ui_e2e_test_scope() == platform_test_scope
        assert TEST_SCOPE_HEADER not in Context().run(client.build_request, "GET", url).headers
