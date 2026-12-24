"""Worker-local catalog for integration tests that reconcile the entire registry."""

from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from oxyde import execute_raw
from oxyde.db.pool import AsyncDatabase

from core.db.oxyde_runtime import database_scope
from tests.fixtures.test_database_env import TEST_DATABASE_ENV


@pytest.fixture(scope="session")
async def mcp_catalog_pool() -> AsyncIterator[AsyncDatabase]:
    """The ASGI service and the test use different tasks and transactions in the same worker."""
    schema = f"catalog_{uuid4().hex}"
    url = TEST_DATABASE_ENV["DATABASE__FLOWS_URL"]
    separator = "&" if "?" in url else "?"
    url += f"{separator}options=-csearch_path%3D{schema}%2Cpublic"
    _ = await execute_raw(f"CREATE SCHEMA {schema}", using="flows")
    try:
        for table in ("mcp_catalog", "mcp_servers"):
            _ = await execute_raw(
                f"CREATE TABLE {schema}.{table} (LIKE public.{table} INCLUDING ALL)", using="flows",
            )
        async with AsyncDatabase(url, name=schema, auto_register=False) as pool:
            yield pool
    finally:
        _ = await execute_raw(f"DROP SCHEMA {schema} CASCADE", using="flows")


@pytest.fixture
async def isolated_mcp_catalog(mcp_catalog_pool: AsyncDatabase) -> AsyncIterator[None]:
    # Only ever clean the worker's own two tables, even if the driver lost search_path.
    schema = mcp_catalog_pool.name
    _ = await execute_raw(f"TRUNCATE {schema}.mcp_catalog, {schema}.mcp_servers", client=mcp_catalog_pool)
    with database_scope("flows", mcp_catalog_pool):
        yield
