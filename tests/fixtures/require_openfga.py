"""Opt-in store readiness for services using OpenFGA for every operation."""

import pytest

from core.config.models import OpenFGAConfig


@pytest.fixture(autouse=True)
def require_openfga(openfga_settings: OpenFGAConfig) -> None:
    _ = openfga_settings
