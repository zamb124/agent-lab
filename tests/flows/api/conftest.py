"""Эталонный агент для чтения и запуска через A2A."""

import pytest


@pytest.fixture
def flow_id() -> str:
    return "example_react"
