"""
Тесты запросов доступа к entities.

AccessRequest — copy-workflow document; approve/reject gate — OpenFGA CAN_SHARE
(не SQL AccessGrant и не сравнение owner_id).
"""

import asyncio

import pytest
from httpx2 import AsyncClient, Response

from tests.networkle.e2e._json_helpers import http_json, object_list, object_str


def _entity_id(response: Response) -> str:
    return object_str(http_json(response).get("entity_id"), field="entity_id")


def _access_request_id(response: Response) -> str:
    return object_str(
        http_json(response).get("access_request_id"),
        field="access_request_id",
    )


class TestAccessRequests:
    """Запросы доступа к entities"""

    @pytest.mark.asyncio
    async def test_request_access_to_entity(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Запрос доступа к скрытой entity"""
        entity_resp = await networkle_client.post("/networkle/api/v1/entities", json={
            "entity_type": "note",
            "name": f"Private note {unique_id}",
        }, headers=auth_headers_system)
        assert entity_resp.status_code == 200, entity_resp.text
        entity_id = _entity_id(entity_resp)

        request_resp = await networkle_client.post("/networkle/api/v1/access-requests", json={
            "resource_type": "entity",
            "resource_id": entity_id,
            "message": f"Нужен доступ для работы над проектом {unique_id}",
        }, headers=auth_headers_system)
        assert request_resp.status_code == 200

        request = http_json(request_resp)
        assert "access_request_id" in request
        assert "request_id" not in request
        assert object_str(request.get("status"), field="status") == "pending"
        assert object_str(request.get("resource_id"), field="resource_id") == entity_id

    @pytest.mark.asyncio
    async def test_approve_access_request(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Владелец одобряет запрос доступа"""
        entity_resp = await networkle_client.post("/networkle/api/v1/entities", json={
            "entity_type": "note",
            "name": f"Note {unique_id}",
        }, headers=auth_headers_system)
        assert entity_resp.status_code == 200, entity_resp.text
        entity_id = _entity_id(entity_resp)

        request_resp = await networkle_client.post("/networkle/api/v1/access-requests", json={
            "resource_type": "entity",
            "resource_id": entity_id,
            "message": "Прошу доступ",
        }, headers=auth_headers_system)
        assert request_resp.status_code == 200, request_resp.text
        access_request_id = _access_request_id(request_resp)

        approve_resp = await networkle_client.put(
            f"/networkle/api/v1/access-requests/{access_request_id}",
            json={"status": "approved"},
            headers=auth_headers_system,
        )
        assert approve_resp.status_code == 200

        get_resp = await networkle_client.get(
            f"/networkle/api/v1/access-requests/{access_request_id}",
            headers=auth_headers_system,
        )
        request = http_json(get_resp)
        assert object_str(request.get("status"), field="status") == "approved"

    @pytest.mark.asyncio
    async def test_reject_access_request(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Владелец отклоняет запрос"""
        entity_resp = await networkle_client.post("/networkle/api/v1/entities", json={
            "entity_type": "note",
            "name": f"Note {unique_id}",
        }, headers=auth_headers_system)
        assert entity_resp.status_code == 200, entity_resp.text
        entity_id = _entity_id(entity_resp)

        request_resp = await networkle_client.post("/networkle/api/v1/access-requests", json={
            "resource_type": "entity",
            "resource_id": entity_id,
            "message": "Запрос",
        }, headers=auth_headers_system)
        assert request_resp.status_code == 200, request_resp.text
        access_request_id = _access_request_id(request_resp)

        reject_resp = await networkle_client.put(
            f"/networkle/api/v1/access-requests/{access_request_id}",
            json={"status": "rejected"},
            headers=auth_headers_system,
        )
        assert reject_resp.status_code == 200

    @pytest.mark.asyncio
    async def test_list_pending_requests(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Список запросов на рассмотрении"""
        entity_resp = await networkle_client.post("/networkle/api/v1/entities", json={
            "entity_type": "note",
            "name": f"Note {unique_id}",
        }, headers=auth_headers_system)
        assert entity_resp.status_code == 200, entity_resp.text
        entity_id = _entity_id(entity_resp)

        request_resp = await networkle_client.post("/networkle/api/v1/access-requests", json={
            "resource_type": "entity",
            "resource_id": entity_id,
            "message": f"Запрос {unique_id}",
        }, headers=auth_headers_system)
        assert request_resp.status_code == 200
        access_request_id = _access_request_id(request_resp)

        list_resp = await networkle_client.get(
            "/networkle/api/v1/access-requests?status=pending",
            headers=auth_headers_system,
        )
        assert list_resp.status_code == 200

        requests = object_list(http_json(list_resp).get("items"))
        matched = [
            request_row
            for request_row in requests
            if object_str(request_row.get("access_request_id"), field="access_request_id")
            == access_request_id
        ]
        if len(matched) >= 1:
            assert object_str(matched[0].get("status"), field="status") == "pending"
            return

        for _attempt in range(20):
            await asyncio.sleep(0.1)
            list_resp = await networkle_client.get(
                "/networkle/api/v1/access-requests?status=pending",
                headers=auth_headers_system,
            )
            assert list_resp.status_code == 200
            requests = object_list(http_json(list_resp).get("items"))
            matched = [
                request_row
                for request_row in requests
                if object_str(request_row.get("access_request_id"), field="access_request_id")
                == access_request_id
            ]
            if len(matched) >= 1:
                assert object_str(matched[0].get("status"), field="status") == "pending"
                return

        raise AssertionError(
            f"pending access request {access_request_id!r} not found in list after create"
        )
