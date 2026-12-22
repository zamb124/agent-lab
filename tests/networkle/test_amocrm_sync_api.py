"""AmoCRM: фоновый импорт через POST sync / custom_fields (контракт HTTP без проверки воркера)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import cast

import pytest
from httpx2 import AsyncClient, Response

from apps.networkle.models.task import NetworkleTask
from tests.networkle.builders import insert_task
from tests.networkle.e2e._json_helpers import json_object, object_str

pytestmark = pytest.mark.timeout(30, func_only=True)


def _http_json(response: Response) -> dict[str, object]:
    return json_object(cast(object, response.json()))


@pytest.mark.asyncio
async def test_amocrm_sync_returns_202(
    networkle_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    ns = f"g_{unique_id}"
    resp = await networkle_client.post(
        f"/networkle/api/v1/namespaces/{ns}/integrations/amocrm/sync",
        headers=auth_headers_system,
    )
    assert resp.status_code == 202, resp.text
    data = _http_json(resp)
    assert data.get("task_type") == "namespace_integration_job"
    assert data.get("namespace") == ns
    task_id = object_str(data.get("task_id"), field="task_id")
    assert len(task_id) > 0
    status = data.get("status")
    assert status in ("pending", "running")


@pytest.mark.asyncio
async def test_amocrm_custom_fields_sync_returns_202(
    networkle_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    ns = f"g_{unique_id}"
    resp = await networkle_client.post(
        f"/networkle/api/v1/namespaces/{ns}/integrations/amocrm/custom_fields/sync",
        headers=auth_headers_system,
    )
    assert resp.status_code == 202, resp.text
    data = _http_json(resp)
    assert data.get("task_type") == "namespace_integration_job"
    assert data.get("namespace") == ns
    task_id = object_str(data.get("task_id"), field="task_id")
    assert len(task_id) > 0


@pytest.mark.asyncio
async def test_amocrm_sync_active_conflict(
    networkle_client: AsyncClient,
    networkle_di,
    auth_headers_system: dict[str, str],
    unique_id: str,
    system_user_id: str,
) -> None:
    ns = f"g_{unique_id}"
    now = datetime.now(timezone.utc)
    running = NetworkleTask(
        task_id=f"amo-running-{unique_id}",
        task_type="namespace_integration_job",
        status="running",
        stage="leads",
        progress_pct=10,
        company_id="system",
        namespace=ns,
        user_id=system_user_id,
        payload={"provider_id": "amocrm", "job": "entities", "stats": {}},
        started_at=now,
        created_at=now,
        updated_at=now,
    )
    await insert_task(running, "system", ns, system_user_id)

    resp = await networkle_client.post(
        f"/networkle/api/v1/namespaces/{ns}/integrations/amocrm/sync",
        headers=auth_headers_system,
    )
    assert resp.status_code == 409, resp.text
    conflict_body = _http_json(resp)
    assert conflict_body["error_code"] == "conflict"
    detail = conflict_body["detail"]
    assert isinstance(detail, str)
    assert "уже выполняется" in detail
