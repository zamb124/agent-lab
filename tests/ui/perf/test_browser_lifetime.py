"""One launch per profile, independent sessions even on the same worker."""

import asyncio

from scripts.testing.resources import ui_resource
from tests.fixtures.chromium import Browsers


async def test_parallel_clients_share_browser_only(browsers: Browsers) -> None:
    endpoints = await asyncio.gather(ui_resource("chromium"), ui_resource("chromium"))
    assert endpoints[0] == endpoints[1]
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
