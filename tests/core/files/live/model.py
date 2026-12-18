"""Explicit real provider for file acceptance."""

import os

import pytest

from tests.core.clients.live_llm_provider_helpers import configured_smoke_model


def live_file_model() -> str:
    provider = os.environ.get("FILES_LIVE_PROVIDER", "google")
    model = os.environ.get("FILES_LIVE_MODEL") or configured_smoke_model(provider)
    if not model or model.startswith("mock-"):
        pytest.fail("Configure a real model for the live file tests")
    return f"{provider}:{model}"
