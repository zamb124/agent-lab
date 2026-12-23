"""SandboxClient против ASGI sandbox capability."""

from __future__ import annotations

import pytest

from core.capabilities import CapabilityDocumentation

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("language", ["python"])
async def test_sandbox_client_get_documentation(language: str, sdk_documentation: CapabilityDocumentation) -> None:
    docs = sdk_documentation
    assert docs.markdown.strip()
    assert docs.version.strip()
    assert docs.language == language
    assert docs.namespaces
