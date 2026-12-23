"""One launch per profile, independent sessions even on the same worker."""

import asyncio

from scripts.testing.resources import ui_resource
from tests.fixtures.chromium import Browsers


async def test_parallel_clients_share_browser_only(browsers: Browsers) -> None:
    endpoints = await asyncio.gather(*(ui_resource("chromium") for _ in range(32)))
    assert len(set(endpoints)) == 1
    first, second = await asyncio.gather(browsers.get("chromium"), browsers.get("chromium"))
    assert first is second
    left = await first.new_context()
    try:
        await left.add_cookies([{"name": "tenant", "value": "left", "url": "http://localhost"}])
        right = await second.new_context()
        try:
            assert not await right.cookies()
            assert (await left.cookies())[0].get("value") == "left"
        finally:
            await right.close()
    finally:
        await left.close()


async def test_closing_one_worker_preserves_neighbour(browsers: Browsers) -> None:
    shared, neighbour = await asyncio.gather(browsers.get("chromium"), browsers.connect("chromium"))
    context = await shared.new_context()
    try:
        page = await context.new_page()
        await page.set_content("<title>original</title>")
        try:
            assert not neighbour.contexts
            other = await neighbour.new_context()
            await other.add_cookies([{"name": "tenant", "value": "other", "url": "http://localhost"}])
            assert not await context.cookies()
        finally:
            await neighbour.close()
        assert await page.title() == "original"
    finally:
        await context.close()


async def test_disconnected_client_rejoins_same_browser_once(browsers: Browsers) -> None:
    endpoint = await ui_resource("chromium")
    client = await browsers.get("chromium")
    await client.close()
    assert not client.is_connected()
    first, second = await asyncio.gather(browsers.get("chromium"), browsers.get("chromium"))
    assert first is second and first is not client
    assert await ui_resource("chromium") == endpoint
    async with await first.new_context() as context:
        page = await context.new_page()
        await page.set_content("<title>reconnected</title>")
        assert await page.title() == "reconnected"
