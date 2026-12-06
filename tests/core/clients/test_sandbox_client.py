"""SandboxClient против ASGI sandbox capability."""

from __future__ import annotations

import pytest

from core.clients.sandbox_client import SandboxClient
from core.clients.service_client import ServiceClient
from core.config import get_settings

pytestmark = pytest.mark.asyncio


async def test_sandbox_client_get_documentation() -> None:
    docs = await SandboxClient(ServiceClient(), get_settings().server).get_documentation("python")
    assert docs.markdown.strip()
    assert docs.version.strip()
    assert docs.language == "python"
    assert docs.namespaces
