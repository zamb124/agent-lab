"""A flow owns its program through save, reload, library replacement and removal."""

import pytest
from httpx2 import AsyncClient, Response

from apps.flows.di import FlowsDi
from apps.flows.src.models import FlowConfig
from apps.flows.src.tools.code_tool import CodeTool
from apps.flows.src.tools.programs import tool_source
from core.types import (
    JsonObject,
    JsonValue,
    parse_json_object,
    require_json_array,
    require_json_object,
)
from tests.flows.fixtures.state import workflow_state

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


def _body(response: Response) -> JsonObject:
    assert response.status_code == 200, response.text
    return parse_json_object(response.text, "response")


def _field(parent: JsonObject, *path: str) -> JsonObject:
    for key in path:
        parent = require_json_object(parent[key], key)
    return parent


def _program(node: JsonObject) -> JsonObject:
    [tool] = require_json_array(node["tools"], "tools")
    return require_json_object(tool, "tool")


def _flow(flow_id: str, tool: JsonValue) -> JsonObject:
    return {
        "flow_id": flow_id, "name": flow_id, "entry": "main",
        "nodes": {"main": {"node_type": "llm_node", "prompt": "Hi", "tools": [tool]}},
        "edges": [{"from_node": "main", "to_node": None}],
    }


async def test_version_storage_rejects_a_code_node_with_only_a_catalog_name(unique_id: str) -> None:
    flow_id = f"incomplete_{unique_id}"
    raw: JsonObject = {"node_type": "code", "tool_id": "ask_user"}
    for in_branch in (False, True):
        payload = _flow(flow_id, "ask_user")
        if in_branch:
            payload["branches"] = {"other": {"name": "Other", "nodes": {"main": raw}}}
        else:
            payload["nodes"] = {"main": raw}
        flow = FlowConfig.model_validate(payload)
        with pytest.raises(ValueError, match="main: tool 'ask_user' requires an embedded program"):
            _ = await FlowConfig.create_version(flow)
        assert await FlowConfig.current_for_flow(flow_id) is None


async def test_platform_selection_is_complete_and_local_on_first_save(
    client: AsyncClient, unique_id: str, auth_headers_system: dict[str, str],
) -> None:
    flow_id = f"copy_{unique_id}"
    url = f"/flows/api/v1/flows/{flow_id}"
    headers = auth_headers_system
    response = await client.post("/flows/api/v1/flows/", headers=headers, json=_flow(flow_id, "ask_user"))
    assert response.status_code == 200, response.text
    try:
        fetched = await client.get(url, headers=headers)
        assert fetched.status_code == 200, fetched.text
        program = _program(_field(_body(fetched), "nodes", "main"))
        assert program["code"] == tool_source("ask_user")
        assert program["language"] == "python" and program["entrypoint"] == "run"
        assert "question" in _field(program, "parameters_schema", "properties")
        assert not {"builtin", "tool_row_id", "company_id", "sdk_operation", "program_id"} & program.keys()
        rejected = await client.put(url, headers=headers, json=_flow(flow_id, {**program, "code": "  "}))
        assert rejected.status_code == 400, rejected.text
        unchanged = _body(await client.get(url, headers=headers))
        assert unchanged["version"] == _body(fetched)["version"]
        assert _program(_field(unchanged, "nodes", "main")) == program
        program.update(tool_id="my_question", description="Local", program_id="a" * 64)
        updated = await client.put(url, headers=headers, json=_flow(flow_id, program))
        assert updated.status_code == 200, updated.text
        saved = _program(_field(_body(updated), "nodes", "main"))
        assert "program_id" not in saved
        assert saved["tool_id"] == "my_question" and saved["description"] == "Local"
        assert saved["code"] == program["code"]
    finally:
        _ = await client.delete(url, headers=headers)


@pytest.mark.sandbox_vm
async def test_two_graphs_keep_independent_programs_after_catalog_removal(
    client: AsyncClient, unique_id: str, auth_headers_system: dict[str, str],
    di: FlowsDi, signed_tool_actor: str,
) -> None:
    async def execute(graph: str, document: JsonObject) -> JsonValue:
        tool = await di.tool_registry.materialize(document)
        assert isinstance(tool, CodeTool) and tool.direct is None
        assert tool.program.program_id == document["program_id"]
        state = workflow_state(flow_id=graph, unique_id=unique_id, user_id=signed_tool_actor)
        return await tool.run({}, state)

    headers = auth_headers_system
    name = f"template_{unique_id}"
    graphs = [f"first_{unique_id}", f"second_{unique_id}"]
    versions = ["async def run(args, state):\n    return 17\n", "async def run(args, state):\n    return 23\n"]
    url = f"/flows/api/v1/tools/{name}"
    try:
        for i, graph in enumerate(graphs):
            response = await client.post("/flows/api/v1/tools/", headers=headers, json={
                "tool_id": name, "code": versions[i], "description": graph,
                "entrypoint": "run", "parameters_schema": {"type": "object", "properties": {}},
            })
            assert response.status_code == 200, response.text
            created = await client.post("/flows/api/v1/flows/", headers=headers, json=_flow(graph, name))
            assert created.status_code == 200, created.text
            removed = await client.delete(url, headers=headers)
            assert removed.status_code == 200, removed.text
        publications: list[str] = []
        snapshots: list[JsonObject] = []
        for i, graph in enumerate(graphs):
            fetched = await client.get(f"/flows/api/v1/flows/{graph}", headers=headers)
            assert fetched.status_code == 200, fetched.text
            snapshots.append(_body(fetched))
            program = _program(_field(snapshots[i], "nodes", "main"))
            assert program["code"] == versions[i] and program["description"] == graph
            publication = program["program_id"]
            assert isinstance(publication, str) and len(publication) == 64
            publications.append(publication)
            assert await execute(graph, program) == (17, 23)[i]
        assert len(set(publications)) == 2
        replacement: JsonObject = {
            "tool_id": "ask_user", "code": versions[0], "program_id": publications[1],
            "entrypoint": "run", "parameters_schema": {"type": "object", "properties": {}},
        }
        changed = await client.put(f"/flows/api/v1/flows/{graphs[1]}", headers=headers, json=_flow(graphs[1], replacement))
        assert changed.status_code == 200, changed.text
        local = _program(_field(_body(changed), "nodes", "main"))
        assert local["code"] == versions[0] and local["tool_id"] == "ask_user"
        # Removing the template also changes the SDK manifest. Compare against a
        # fresh validation in this context, then verify the actual returned value.
        validation = _body(await client.post("/flows/api/v1/code/validate", headers=headers, json={
            "kind": "tool", "code": versions[0], "entrypoint": "run", "flow_id": graphs[1],
        }))
        assert validation["valid"] is True
        assert local["program_id"] == validation["program_id"] != replacement["program_id"]
        assert await execute(graphs[1], local) == 17
        library = await client.get("/flows/api/v1/tools/ask_user", headers=headers)
        assert _body(library)["code"] == tool_source("ask_user")

        # Restoring a historical graph cannot reselect a deleted template or reuse the latest pin.
        graph_url = f"/flows/api/v1/flows/{graphs[1]}"
        rollback_version = snapshots[1]["version"]
        rolled_back = _body(await client.post(f"{graph_url}/versions/{rollback_version}/rollback", headers=headers))
        assert rolled_back["version"] == rollback_version
        restored = _body(await client.get(graph_url, headers=headers))
        assert restored["version"] == rollback_version
        original = _program(_field(restored, "nodes", "main"))
        assert original == _program(_field(snapshots[1], "nodes", "main"))
        assert await execute(graphs[1], original) == 23
        untouched = _body(await client.get(f"/flows/api/v1/flows/{graphs[0]}", headers=headers))
        assert _program(_field(untouched, "nodes", "main")) == _program(_field(snapshots[0], "nodes", "main"))
    finally:
        for graph in graphs:
            _ = await client.delete(f"/flows/api/v1/flows/{graph}", headers=headers)


async def test_catalog_node_owns_its_code_on_creation_and_edit(
    client: AsyncClient, unique_id: str, auth_headers_system: dict[str, str],
) -> None:
    node_id = f"copy_node_{unique_id}"
    url = "/flows/api/v1/nodes"
    payload: JsonObject = {
        "node_id": node_id, "node_type": "llm_node", "name": "Ask", "description": "Catalog node",
        "prompt": "Ask a question", "tools": [{"tool_id": "ask_user", "tool_exception_as_response": False}],
    }
    created = await client.post(url, headers=auth_headers_system, json=payload)
    assert created.status_code == 200, created.text
    try:
        program = _program(_body(created))
        assert program["code"] == tool_source("ask_user")
        assert "question" in _field(program, "parameters_schema", "properties")
        assert program["tool_exception_as_response"] is False
        edited = "async def run(args, state):\n    return args['question']\n"
        payload["tools"] = [{"tool_id": "local_question", "code": edited, "parameters_schema": program["parameters_schema"]}]
        updated = await client.put(f"{url}/{node_id}", headers=auth_headers_system, json=payload)
        assert updated.status_code == 200, updated.text
        stored = await client.get(f"{url}/{node_id}", headers=auth_headers_system)
        saved = _program(_body(stored))
        assert saved["code"] == edited and saved["tool_id"] == "local_question"
    finally:
        _ = await client.delete(f"{url}/{node_id}", headers=auth_headers_system)


async def test_branch_programs_survive_independent_edits_and_reject_missing_selections(
    client: AsyncClient, unique_id: str, auth_headers_system: dict[str, str],
) -> None:
    flow_id = f"copy_branch_{unique_id}"
    url = f"/flows/api/v1/flows/{flow_id}"
    headers = auth_headers_system
    payload = _flow(flow_id, "ask_user")
    payload["branches"] = {
        "other": {"name": "Other", "entry": "main", "nodes": _flow(flow_id, "calculator")["nodes"]},
    }
    created = await client.post("/flows/api/v1/flows/", headers=headers, json=payload)
    assert created.status_code == 200, created.text
    try:
        stored = await client.get(url, headers=headers)
        branch = _field(_body(stored), "branches", "other")
        program = _program(_field(branch, "nodes", "main"))
        assert program["code"] == tool_source("calculator")
        program.update(tool_id="ask_user", description="Branch only")
        branch_url = f"/flows/api/v1/{flow_id}/branches/other"
        updated = await client.put(branch_url, headers=headers, json={"name": "New", "nodes": _flow(flow_id, program)["nodes"]})
        assert updated.status_code == 200, updated.text
        latest = _body(await client.get(url, headers=headers))
        root = _program(_field(latest, "nodes", "main"))
        local = _program(_field(latest, "branches", "other", "nodes", "main"))
        assert root["tool_id"] == local["tool_id"] == "ask_user"
        assert root["code"] == tool_source("ask_user")
        assert local["code"] == tool_source("calculator") and local["description"] == "Branch only"
        rejected = await client.put(branch_url, headers=headers, json={
            "name": "Bad", "nodes": _flow(flow_id, f"missing_{unique_id}")["nodes"],
        })
        assert rejected.status_code == 400
        assert _body(await client.get(url, headers=headers))["version"] == latest["version"]
    finally:
        _ = await client.delete(url, headers=headers)


@pytest.mark.sandbox_vm
async def test_dynamic_tool_calls_use_only_the_saved_programs(
    client: AsyncClient, unique_id: str, auth_headers_system: dict[str, str],
    di: FlowsDi, signed_tool_actor: str,
) -> None:
    flow_id = f"nested_{unique_id}"
    target = f"private_{unique_id}"
    parent = f"caller_{unique_id}"
    headers = auth_headers_system
    library = "/flows/api/v1/tools/"
    graphs = "/flows/api/v1/flows/"
    schema: JsonObject = {"type": "object", "properties": {}}

    async def create(tool_id: str, code: str, children: list[JsonValue]) -> JsonObject:
        return _body(await client.post(library, headers=headers, json={
            "tool_id": tool_id, "code": code, "tools": children, "parameters_schema": schema,
        }))

    try:
        original = "async def run(args, state):\n    return 17\n"
        _ = await create(target, original, [])
        source = f"async def run(args, state):\n    name = {target!r}\n    return await tools.call(name)\n"
        _ = await create(parent, source, [target])
        options = _body(await client.get(library + "all", headers=headers, params={
            "picker_category": "dependency", "q": target,
        }))
        assert [require_json_object(row)["tool_id"] for row in require_json_array(options["items"])] == [target]
        payload = _flow(flow_id, parent)
        payload["nodes"] = {**_field(payload, "nodes"), "code_copy": {"node_type": "code", "tool_id": parent}}
        payload["edges"] = [{"from_node": "main", "to_node": "code_copy"}, {"from_node": "code_copy", "to_node": None}]
        _ = _body(await client.post(graphs, headers=headers, json=payload))
        for key in (target, parent):
            deleted = await client.delete(library + key, headers=headers)
            assert deleted.status_code == 200, deleted.text
        _ = await create(target, "async def run(args, state):\n    return 99\n", [])
        saved = _body(await client.get(graphs + flow_id, headers=headers))
        program = _program(_field(saved, "nodes", "main"))
        assert program["code"] == source
        assert _program(program)["code"] == original
        code_node = _field(saved, "nodes", "code_copy")
        assert code_node["code"] == source
        assert code_node["tools"] == program["tools"]
        assert "program_id" not in _program(code_node)
        assert code_node["program_id"]
        tool = await di.tool_registry.materialize(program)
        state = workflow_state(flow_id=flow_id, unique_id=unique_id, user_id=signed_tool_actor)
        assert await tool.run({}, state) == 17
        # The editor runs unsaved source through CodeNode with the same private SDK.
        draft: JsonObject = {
            "code": source.replace("return await", "state['answer'] = await"),
            "tools": program["tools"],
        }
        async def run_draft() -> JsonObject:
            return _body(await client.post("/flows/api/v1/code/execute", headers=headers, json={
                "node_type": "code", "node_config": draft, "state": {},
            }))

        result = await run_draft()
        assert result["success"] is True, result.get("error")
        assert _field(result, "output_state")["answer"] == 17
        draft["tools"] = []
        denied = await run_draft()
        assert denied["success"] is False
        assert denied.get("error")
        removed = await client.delete(library + target, headers=headers)
        assert removed.status_code == 200
        assert await tool.run({}, state) == 17
    finally:
        _ = await client.delete(graphs + flow_id, headers=headers)
        for key in (target, parent):
            _ = await client.delete(library + key, headers=headers)


async def test_catalog_lists_and_detail_share_the_same_executable_template(
    client: AsyncClient, unique_id: str, auth_headers_system: dict[str, str],
) -> None:
    url = "/flows/api/v1/tools/"
    name = f"copy_wiki_{unique_id}"
    headers = auth_headers_system

    async def get(path: str) -> JsonObject:
        return _body(await client.get(url + path, headers=headers))

    template = await get("wiki_create_page")
    alias = _body(await client.post(url, headers=headers, json={
        "tool_id": name, "code": template["code"], "entrypoint": "run",
        "parameters_schema": template["parameters_schema"],
    }))
    try:
        assert alias["effects"] == template["effects"] == ["create"]
        assert alias["confirmation_floor"] == template["confirmation_floor"] == "preview"
        assert alias == await get(name)
        assert [alias] == (await get(f"all?picker_category=code&q={name}"))["items"]
        page = await get("?limit=2000")
        rows = [require_json_object(row) for row in require_json_array(page["items"])]
        by_id = {str(row["tool_id"]): row for row in rows}
        assert len(rows) == len(by_id)
        assert by_id[name] == alias
        assert by_id["wiki_create_page"] == template
        assert by_id["ask_user"]["code"] == tool_source("ask_user")
        assert not {"sandbox_codegen", "load_agent_skill", "read_agent_skill_reference"} & by_id.keys()
    finally:
        _ = await client.delete(url + name, headers=headers)
