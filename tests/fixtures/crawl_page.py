"""A host HTTP page reachable from Search and the stack Chromium container."""

from collections.abc import AsyncIterator

import pytest
from aiohttp import web

from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server

_JS_PAGE_HTML = """<!DOCTYPE html>
<html><head><title>JS crawl fixture</title></head>
<body><div id="content"></div>
<script>
document.getElementById('content').textContent =
  'Runet browser fallback fixture paragraph with enough extractable text for crawl indexing pipeline validation.';
for (const path of ['first', 'second']) {
    const link = document.createElement('a');
    link.href = 'https://example.com/' + path;
    link.textContent = path;
    document.body.append(link);
}
</script>
</body></html>"""


@pytest.fixture
async def js_page_url() -> AsyncIterator[str]:
    async def _handler(_request: web.Request) -> web.Response:
        return web.Response(text=_JS_PAGE_HTML, content_type="text/html")

    app = web.Application()
    app.router.add_get("/", _handler)
    async with ephemeral_web_server(app) as origin:
        yield origin.replace("127.0.0.1", "crawl.lvh.me") + "/"
