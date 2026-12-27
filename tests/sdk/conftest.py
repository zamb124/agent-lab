"""Run every SDK test with real service clients and workers."""

from pathlib import Path

import httpx2
import pytest


@pytest.fixture
def client(client: httpx2.AsyncClient) -> httpx2.AsyncClient:
    """Every SDK call uses a supported OAuth issuer on the real ASGI client."""
    client.base_url = httpx2.URL("http://localhost")
    return client


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    root = Path(__file__).parent
    for item in items:
        if item.path.is_relative_to(root):
            item.add_marker(pytest.mark.no_test_doubles)
            item.add_marker(pytest.mark.no_service_client_patch)
