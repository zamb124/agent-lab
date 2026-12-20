"""Run every SDK test with real service clients and workers."""

from pathlib import Path

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    root = Path(__file__).parent
    for item in items:
        if item.path.is_relative_to(root):
            item.add_marker(pytest.mark.no_test_doubles)
            item.add_marker(pytest.mark.no_service_client_patch)
