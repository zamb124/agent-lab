"""Sandbox readiness for integration and end-to-end scenarios."""

import pytest


@pytest.fixture(autouse=True)
def require_sandbox(sandbox_services: dict[str, str]) -> None:
    _ = sandbox_services
