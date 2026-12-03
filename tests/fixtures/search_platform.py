"""Предусловия search-worker для любого теста, который ходит в search: system admin и runet-индекс."""

from __future__ import annotations

import pytest_asyncio

from apps.frontend.di import FrontendDi
from tests.fixtures.search_runet import ensure_runet_platform_index_seeded
from tests.fixtures.system_admin import ensure_test_system_admin


@pytest_asyncio.fixture(scope="session")
async def search_worker_prerequisites(
    setup_database_before_tests: None,
    frontend_di: FrontendDi,
) -> None:
    """Worker context (build_system_admin_job_context) и seed runet требуют system admin email."""
    _ = setup_database_before_tests
    await ensure_test_system_admin(frontend_di.authz_service)
    await ensure_runet_platform_index_seeded()
