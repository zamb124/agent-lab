"""Check that the two exported searches reproduce the same UI request."""

import shlex
from typing import Literal
from urllib.parse import urlsplit

from playwright.async_api import Locator, expect

from core.types import JsonObject, parse_json_object
from tests.ui.e2e.networkle_activity_tasks_helpers import NETWORKLE_API_PREFIX


async def inspect_memory_examples(
    reuse: Locator, operation: Literal["recall", "read"],
) -> tuple[str, JsonObject]:
    await reuse.locator("summary").click()
    codes = reuse.locator("code")
    await expect(codes).to_have_count(2)
    command = await codes.first.inner_text()
    args = shlex.split(command)
    assert args[0] == "curl"
    urls = [arg for arg in args if arg.startswith(("http://", "https://"))]
    assert len(urls) == 1
    assert urlsplit(urls[0]).path == f"{NETWORKLE_API_PREFIX}/memory/{operation}"
    payload = parse_json_object(args[args.index("--data") + 1])
    assert parse_json_object(await codes.last.inner_text()) == {
        "name": f"networkle_memory_{operation}", "arguments": payload,
    }
    return command, payload
