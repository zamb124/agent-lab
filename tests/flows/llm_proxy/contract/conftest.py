"""Contract tests for OpenAI-compatible LLM proxy (real HTTP + MockLLM)."""

from __future__ import annotations

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if not str(item.nodeid).startswith("tests/flows/llm_proxy/contract/"):
            continue
        item.add_marker(pytest.mark.timeout(120))
