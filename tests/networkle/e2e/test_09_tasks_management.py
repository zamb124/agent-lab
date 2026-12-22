"""
Тесты задач NETWORKLE как графовых узлов + native activity-tasks workspace.

Cutover: NETWORKLE `entity_type=task` — графовый узел; work-семантика — WorkItem(networkle_activity).
Primary create path Networkle — POST /networkle/api/v1/activity-tasks.
Полное покрытие пары и cross-service мутаций — test_networkle_work_item_pairing.py,
test_networkle_activity_tasks.py.
"""


import pytest
from httpx2 import AsyncClient, Response

from core.worktracker.models import Board, WorkItem, WorkItemKind, WorkItemState
from tests.networkle.e2e._json_helpers import http_json, object_list, object_str


def _entity_id(response: Response) -> str:
    return object_str(http_json(response).get("entity_id"), field="entity_id")


def _query_items(response: Response) -> list[dict[str, object]]:
    return object_list(http_json(response).get("items"))


class TestTasksManagement:
    """Задачи NETWORKLE (графовый узел + парный WorkItem + activity-tasks facade)."""

    @pytest.mark.asyncio
    async def test_create_task_is_graph_node_without_work_fields(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        response = await networkle_client.post("/networkle/api/v1/entities", json={
            "entity_type": "task",
            "name": f"Задача {unique_id}",
            "description": "Описание задачи",
            "tags": ["важно", "проект-x"],
            "namespace": f"g_{unique_id}",
        }, headers=auth_headers_system)
        assert response.status_code == 200
        task = http_json(response)
        assert object_str(task.get("entity_type"), field="entity_type") == "task"
        assert "priority" not in task
        assert "due_date" not in task
        assert "assignees" not in task
        assert isinstance(task.get("work_item_id"), str)
        assert task["work_item_id"]

    @pytest.mark.asyncio
    async def test_create_task_pairs_work_item(
        self,
        networkle_client: AsyncClient,
        networkle_di,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        resp = await networkle_client.post("/networkle/api/v1/entities", json={
            "entity_type": "task",
            "name": f"Paired {unique_id}",
            "namespace": f"g_{unique_id}",
        }, headers=auth_headers_system)
        entity_id = _entity_id(resp)
        item = await WorkItem.any_networkle_activity_by_entity_id("system", entity_id)
        assert item is not None
        assert item.kind is WorkItemKind.NETWORKLE_ACTIVITY
        assert item.state is WorkItemState.OPEN
        assert item.board_id is not None
        board = await Board.require_in_company(
            company_id="system",
            board_id=item.board_id,
        )
        assert board.board_key == "task"

    @pytest.mark.asyncio
    async def test_activity_tasks_create_is_primary_pair_path(
        self,
        networkle_client: AsyncClient,
        networkle_di,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        namespace = f"g_{unique_id}"
        resp = await networkle_client.post(
            "/networkle/api/v1/activity-tasks",
            json={
                "title": f"Primary {unique_id}",
                "namespace": namespace,
                "priority": "high",
                "tags": ["workspace"],
            },
            headers=auth_headers_system,
        )
        assert resp.status_code == 200
        body = http_json(resp)
        entity = body.get("entity")
        work_item = body.get("work_item")
        assert isinstance(entity, dict)
        assert isinstance(work_item, dict)
        assert object_str(entity.get("entity_type"), field="entity_type") == "task"
        assert object_str(work_item.get("kind"), field="kind") == "networkle_activity"
        assert object_str(work_item.get("priority"), field="priority") == "high"
        assert entity.get("work_item_id") == work_item.get("work_item_id")

        listed = await networkle_client.get(
            "/networkle/api/v1/activity-tasks",
            params={"namespace": namespace, "limit": 20, "offset": 0},
            headers=auth_headers_system,
        )
        assert listed.status_code == 200
        items = object_list(http_json(listed).get("items"))
        assert any(
            row.get("work_item_id") == work_item.get("work_item_id") for row in items
        )

        entity_id = object_str(entity.get("entity_id"), field="entity_id")
        persisted = await networkle_di.networkle_work_item_service.get_for_task(
            company_id="system",
            entity_id=entity_id,
        )
        assert persisted is not None
        assert persisted.work_item_id == work_item.get("work_item_id")

    @pytest.mark.asyncio
    async def test_tasks_list_by_user(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
        system_user_id: str,
    ) -> None:
        test_user_id = system_user_id
        namespace = f"g_{unique_id}"
        for i in range(3):
            _ = await networkle_client.post("/networkle/api/v1/entities", json={
                "entity_type": "task",
                "name": f"Task {i} {unique_id}",
                "user_id": test_user_id,
                "namespace": namespace,
            }, headers=auth_headers_system)

        list_resp = await networkle_client.post(
            "/networkle/api/v1/entities/query",
            json={
                "entity_type": "task",
                "namespace": namespace,
                "limit": 100,
                "filters": {"field": "user_id", "op": "$eq", "value": test_user_id},
            },
            headers=auth_headers_system,
        )
        assert list_resp.status_code == 200
        tasks = _query_items(list_resp)
        assert len(tasks) >= 3
        for task_row in tasks:
            assert object_str(task_row.get("user_id"), field="user_id") == test_user_id
            assert isinstance(task_row.get("work_item_id"), str)

    @pytest.mark.asyncio
    async def test_tasks_filter_by_tag(
        self,
        networkle_client: AsyncClient,
        unique_id: str,
        auth_headers_system: dict[str, str],
        system_user_id: str,
    ) -> None:
        test_user_id = system_user_id
        namespace = f"g_{unique_id}"
        _ = await networkle_client.post("/networkle/api/v1/entities", json={
            "entity_type": "task",
            "name": f"Tagged {unique_id}",
            "tags": ["ivan"],
            "user_id": test_user_id,
            "namespace": namespace,
        }, headers=auth_headers_system)

        tagged_resp = await networkle_client.post(
            "/networkle/api/v1/entities/query",
            json={
                "entity_type": "task",
                "namespace": namespace,
                "limit": 100,
                "filters": {
                    "$and": [
                        {"field": "user_id", "op": "$eq", "value": test_user_id},
                        {"field": "tags", "op": "$contains", "value": "ivan"},
                    ],
                },
            },
            headers=auth_headers_system,
        )
        assert tagged_resp.status_code == 200
        tagged = _query_items(tagged_resp)
        assert len(tagged) >= 1

    @pytest.mark.asyncio
    async def test_update_task_lifecycle_status(
        self,
        networkle_client: AsyncClient,
        networkle_di,
        unique_id: str,
        auth_headers_system: dict[str, str],
    ) -> None:
        """Lifecycle status NETWORKLE-узла ≠ канбан WorkItem.state."""
        create_resp = await networkle_client.post("/networkle/api/v1/entities", json={
            "entity_type": "task",
            "name": f"Задача {unique_id}",
            "namespace": f"g_{unique_id}",
        }, headers=auth_headers_system)
        task_id = _entity_id(create_resp)

        update_resp = await networkle_client.put(f"/networkle/api/v1/entities/{task_id}", json={
            "status": "completed",
        }, headers=auth_headers_system)
        assert update_resp.status_code == 200

        get_resp = await networkle_client.get(
            f"/networkle/api/v1/entities/{task_id}", headers=auth_headers_system
        )
        task = http_json(get_resp)
        assert object_str(task.get("status"), field="status") == "completed"

        item = await WorkItem.any_networkle_activity_by_entity_id("system", task_id)
        assert item is not None
        # Lifecycle completed на NETWORKLE-узле не обязан переводить WorkItem в done.
        assert item.state is WorkItemState.OPEN
