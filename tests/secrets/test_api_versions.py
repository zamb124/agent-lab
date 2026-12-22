"""История версий переменной компании через Secrets API."""

import pytest
from httpx2 import AsyncClient

from core.pagination import OffsetPage
from core.variables.models import PlatformVariable
from tests.fixtures.variables_helpers import (
    SECRETS_API_PREFIX,
    upsert_static_variable_via_secrets_http,
)


@pytest.mark.asyncio
async def test_list_variable_versions(secrets_client: AsyncClient, unique_id: str) -> None:
    """Номера из ответов записи совпадают с историей в обратном порядке."""
    key = f"test_versions_{unique_id}"
    for version in (1, 2):
        saved = await upsert_static_variable_via_secrets_http(secrets_client, key, f"v{version}")
        assert saved["version"] == version

    response = await secrets_client.get(f"{SECRETS_API_PREFIX}/variables/{key}/versions")
    assert response.status_code == 200
    page = OffsetPage[PlatformVariable].model_validate_json(response.content)
    assert page.total == 2
    assert [(item.version, item.payload.base.value) for item in page.items] == [(2, "v2"), (1, "v1")]
