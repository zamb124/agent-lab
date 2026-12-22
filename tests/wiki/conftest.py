"""Wiki test constants и OpenFGA fixture.

Fixtures live in `tests.fixtures.wiki` (root `pytest_plugins`).

OpenFGA обязателен для Wiki PDP (нет SQL fallback).
"""

from __future__ import annotations

from tests.fixtures.require_openfga import require_openfga as require_openfga
from tests.fixtures.wiki import API_PREFIX, NAMESPACE_HEADER, PAGES_URL

__all__ = ["API_PREFIX", "NAMESPACE_HEADER", "PAGES_URL"]
