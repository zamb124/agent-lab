"""Тесты для API v1 endpoints."""

import pytest

from tests.flows._a2a_v1 import a2a_headers, a2a_send_message


class TestFlowsAPI:
    """Тесты /api/v1/flows"""

    @pytest.mark.asyncio
    async def test_list_flows(self, client, app, auth_headers_system):
        """Список flows."""
        response = await client.get("/flows/api/v1/flows/", headers=auth_headers_system)
        assert response.status_code == 200
        page = response.json()
        assert "items" in page
        data = page["items"]
        assert isinstance(data, list)
        assert len(data) > 0

    @pytest.mark.asyncio
    async def test_get_flow(self, client, app, auth_headers_system):
        """Получение flow."""
        response = await client.get(
            "/flows/api/v1/flows/example_react", headers=auth_headers_system
        )
        assert response.status_code == 200
        data = response.json()
        assert data["flow_id"] == "example_react"

    @pytest.mark.asyncio
    async def test_get_nonexistent_flow(self, client, app, auth_headers_system):
        """403 для несуществующего flow: Check до existence, без tuples."""
        response = await client.get(
            "/flows/api/v1/flows/nonexistent_flow_xyz", headers=auth_headers_system
        )
        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test_flow_lifecycle(self, client, unique_id, auth_headers_system):
        flow_id = f"inline_{unique_id}"
        path = f"/flows/api/v1/flows/{flow_id}"
        config = {
            "flow_id": flow_id,
            "name": "Inline flow",
            "entry": "main",
            "nodes": {"main": {"node_type": "llm_node", "prompt": "Hello", "tools": []}},
            "edges": [{"from_node": "main", "to_node": None}],
        }
        created = await client.post("/flows/api/v1/flows/", headers=auth_headers_system, json=config)
        assert created.status_code == 200, created.text
        assert created.json()["flow_id"] == flow_id
        config["base_version"] = created.json()["version"]
        config["name"] = "Renamed"
        config["nodes"]["main"]["tools"] = ["nonexistent_tool_abc"]
        invalid = await client.put(path, headers=auth_headers_system, json=config)
        assert invalid.status_code == 400, invalid.text
        assert "nonexistent_tool_abc" in invalid.json()["detail"]
        config["nodes"]["main"]["tools"] = []
        updated = await client.put(path, headers=auth_headers_system, json=config)
        assert updated.status_code == 200, updated.text
        assert updated.json()["name"] == "Renamed"
        deleted = await client.delete(path, headers=auth_headers_system)
        assert deleted.status_code == 200, deleted.text
        assert deleted.json()["status"] == "deleted"
        assert (await client.get(path, headers=auth_headers_system)).status_code == 403
        assert (await client.delete(path, headers=auth_headers_system)).status_code == 403

    @pytest.mark.asyncio
    async def test_create_flow_with_invalid_node_id(
        self, client, app, unique_id, auth_headers_system
    ):
        """Ошибка при создании flow с несуществующим node_id."""
        flow_id = f"test_flow_invalid_node_{unique_id}"
        response = await client.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json={
                "flow_id": flow_id,
                "name": "Test Agent",
                "entry": "main",
                "nodes": {"main": {"node_type": "llm_node", "node_id": "nonexistent_node_xyz"}},
                "edges": [{"from_node": "main", "to_node": None}],
            },
        )
        assert response.status_code == 400
        assert "nonexistent_node_xyz" in response.json()["detail"]

    @pytest.mark.asyncio
    async def test_create_flow_with_valid_tool_id(
        self, client, app, unique_id, auth_headers_system
    ):
        """Создание flow с существующим tool_id."""
        flow_id = f"test_flow_valid_tool_{unique_id}"
        response = await client.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json={
                "flow_id": flow_id,
                "name": "Test Agent",
                "entry": "main",
                "nodes": {
                    "main": {
                        "node_type": "llm_node",
                        "prompt": "You are a test agent",
                        "tools": ["calculator"],
                    }
                },
                "edges": [{"from_node": "main", "to_node": None}],
            },
        )
        assert response.status_code == 200
        await client.delete(f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system)

    @pytest.mark.asyncio
    async def test_create_flow_with_invalid_tool_id(
        self, client, app, unique_id, auth_headers_system
    ):
        """Ошибка при создании flow с несуществующим tool_id."""
        flow_id = f"test_flow_invalid_tool_{unique_id}"
        response = await client.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json={
                "flow_id": flow_id,
                "name": "Test Agent",
                "entry": "main",
                "nodes": {
                    "main": {
                        "node_type": "llm_node",
                        "prompt": "Test",
                        "tools": ["nonexistent_tool_xyz"],
                    }
                },
                "edges": [{"from_node": "main", "to_node": None}],
            },
        )
        assert response.status_code == 400
        assert "nonexistent_tool_xyz" in response.json()["detail"]

    @pytest.mark.asyncio
    async def test_create_flow_with_node_as_tool(self, client, app, unique_id, auth_headers_system):
        """Создание flow с нодой в качестве tool."""
        flow_id = f"test_flow_node_tool_{unique_id}"
        response = await client.post(
            "/flows/api/v1/flows/",
            headers=auth_headers_system,
            json={
                "flow_id": flow_id,
                "name": "Test Agent",
                "entry": "main",
                "nodes": {"main": {"node_type": "llm_node", "prompt": "Test", "tools": ["calculator"]}},
                "edges": [{"from_node": "main", "to_node": None}],
            },
        )
        assert response.status_code == 200
        await client.delete(f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system)


class TestToolsAPI:
    """Тесты /api/v1/tools"""

    @pytest.mark.asyncio
    async def test_list_tools(self, client, app):
        """Список tools."""
        response = await client.get("/flows/api/v1/tools/")
        assert response.status_code == 200
        page = response.json()
        assert "items" in page
        data = page["items"]
        assert isinstance(data, list)

    @pytest.mark.asyncio
    async def test_list_all_tools_includes_builtin_registry_tools(self, client, app):
        """Code picker должен видеть platform tools из ToolRegistry."""
        ids: set[str] = set()
        offset = 0
        page_limit = 20
        while True:
            response = await client.get(
                f"/flows/api/v1/tools/all?picker_category=code&limit={page_limit}&offset={offset}"
            )
            assert response.status_code == 200
            page = response.json()
            assert page["limit"] == page_limit
            for item in page["items"]:
                ids.add(item["tool_id"])
            offset += len(page["items"])
            if len(page["items"]) == 0 or offset >= page["total"]:
                break
        assert "browser_page_markdown" in ids
        assert "schedule_one_time_task" in ids

    @pytest.mark.asyncio
    async def test_create_tool_rejects_platform_builtin_id(
        self, client, app, auth_headers_system
    ):
        response = await client.post(
            "/flows/api/v1/tools/",
            headers=auth_headers_system,
            json={
                "tool_id": "browser_page_markdown",
                "title": "shadow",
                "description": "shadow",
                "code": "async def run(args, state):\n    return args",
                "parameters_schema": {"type": "object", "properties": {}},
            },
        )
        assert response.status_code == 409

    @pytest.mark.asyncio
    async def test_get_tool(self, client, app, auth_headers_system):
        """Получение tool."""
        response = await client.get("/flows/api/v1/tools/calculator", headers=auth_headers_system)
        assert response.status_code == 200
        data = response.json()
        assert data["tool_id"] == "calculator"

    @pytest.mark.asyncio
    async def test_get_nonexistent_tool(self, client, app, auth_headers_system):
        """403 для несуществующего tool: Check до existence, без tuples."""
        response = await client.get(
            "/flows/api/v1/tools/nonexistent_tool", headers=auth_headers_system
        )
        assert response.status_code == 403


@pytest.mark.asyncio
async def test_send_to_nonexistent_flow(client, unique_id, auth_headers_system):
    response = await client.post(
        f"/flows/api/v1/missing_{unique_id}",
        headers=a2a_headers(auth_headers_system),
        json=a2a_send_message("Test"),
    )
    assert response.status_code == 403, response.text
