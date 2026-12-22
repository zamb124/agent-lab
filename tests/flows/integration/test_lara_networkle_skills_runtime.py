"""Lara NetWorkle E2E: MockLLM loads skills and exercises NETWORKLE employee tools via run_flow."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from tests.fixtures.auth import Principal
from tests.fixtures.networkle_test_setup import (
    ensure_entity_type_in_namespace,
)
from tests.flows.agent_skills_harness import (
    LaraTurn,
    load_skills,
    text_response,
    tool_call,
    tool_count,
    tool_json,
    tool_rows,
)
from tests.flows.fixtures.tools import captured_tool_names

pytestmark = [
    pytest.mark.usefixtures("app", "flows_service", "networkle_service"),
    pytest.mark.timeout(180, func_only=True),
]

_BRANCH = "networkle"


async def _seed_types(client, headers: dict[str, str], namespace: str) -> None:
    for type_id, title in (("organization", "Организация"), ("note", "Заметка"), ("task", "Задача")):
        await ensure_entity_type_in_namespace(client, headers, type_id, title, namespace)


@pytest.mark.asyncio
async def test_lara_networkle_unlock_skills(
    lara_employee: LaraTurn,
    lara_workspace: Principal,
    networkle_client,
    mock_llm_capture,
) -> None:
    await _seed_types(networkle_client, lara_workspace.headers, lara_employee.namespace)
    await lara_employee(
        _BRANCH,
        [
            *load_skills(
                "networkle",
                "networkle-entities",
                "networkle-notes",
                "networkle-graph",
                "networkle-ops",
                "work-items",
                "team-directory",
            ),
            text_response("networkle skills ready"),
        ]
    )
    calls = await mock_llm_capture()
    assert "networkle_search_entities" not in captured_tool_names(calls[0])
    unlocked = set().union(*(captured_tool_names(call) for call in calls))
    for tool_name in (
        "networkle_search_entities",
        "networkle_update_entity",
        "networkle_list_notes",
        "networkle_apply_analysis_draft",
        "networkle_list_relationships",
        "networkle_list_suggests",
        "networkle_create_activity_task",
        "work_item_get",
        "team_resolve_user",
    ):
        assert tool_name in unlocked


@pytest.mark.asyncio
async def test_lara_networkle_entity_update_delete(
    lara_employee: LaraTurn,
    lara_workspace: Principal,
    networkle_client,
    unique_id: str,
) -> None:
    await _seed_types(networkle_client, lara_workspace.headers, lara_employee.namespace)
    org_name = f"Org {unique_id}"
    result1 = await lara_employee(
        _BRANCH,
        [
            *load_skills("networkle", "networkle-entities"),
            tool_call(
                "networkle_create_entity",
                entity_type="organization",
                name=org_name,
                description=f"desc {unique_id}",
            ),
            text_response("created"),
        ]
    )
    created = tool_json(result1.tool_results["networkle_create_entity"])
    entity_id = tool_json(created["entity"])["entity_id"]
    assert isinstance(entity_id, str) and entity_id

    updated_name = f"Org updated {unique_id}"
    result2 = await lara_employee(
        _BRANCH,
        [
            *load_skills("networkle", "networkle-entities"),
            tool_call("networkle_get_entity", entity_id=entity_id),
            tool_call("networkle_update_entity", entity_id=entity_id, name=updated_name),
            tool_call("networkle_delete_entity", entity_id=entity_id),
            text_response("entity lifecycle done"),
        ]
    )
    got = tool_json(result2.tool_results["networkle_get_entity"])
    assert isinstance(got.get("entity"), dict)
    updated = tool_json(result2.tool_results["networkle_update_entity"])
    assert tool_json(updated["entity"])["name"] == updated_name
    deleted = tool_json(result2.tool_results["networkle_delete_entity"])
    assert deleted.get("entity_id") == entity_id


@pytest.mark.asyncio
async def test_lara_networkle_note_list_and_discard_draft_path(
    lara_employee: LaraTurn,
    lara_workspace: Principal,
    networkle_client,
    unique_id: str,
) -> None:
    """Create note via entity API path (confirm-first skipped) + list_notes + discard empty draft."""
    await _seed_types(networkle_client, lara_workspace.headers, lara_employee.namespace)
    # note_date default = UTC calendar day (networkle.mdc); local date.today() drifts near midnight.
    today = datetime.now(UTC).date().isoformat()
    note_name = f"Note {unique_id}"
    result = await lara_employee(
        _BRANCH,
        [
            *load_skills("networkle", "networkle-notes", "networkle-entities"),
            tool_call(
                "networkle_create_entity",
                entity_type="note",
                name=note_name,
                description=f"body {unique_id}",
            ),
            tool_call("networkle_list_notes", date_from=today, date_to=today),
            text_response("notes listed"),
        ]
    )
    created = tool_json(result.tool_results["networkle_create_entity"])
    note_id = tool_json(created["entity"])["entity_id"]
    listed = tool_json(result.tool_results["networkle_list_notes"])
    assert tool_count(listed) >= 1
    assert any(
        isinstance(row, dict) and row.get("entity_id") == note_id for row in tool_rows(listed["items"])
    )

    result2 = await lara_employee(
        _BRANCH,
        [
            *load_skills("networkle", "networkle-notes"),
            tool_call("networkle_discard_analysis_draft", note_id=note_id),
            text_response("discard attempted"),
        ]
    )
    discarded = tool_json(result2.tool_results["networkle_discard_analysis_draft"])
    assert discarded.get("note_id") == note_id
    assert discarded.get("status") == "draft_discarded"


@pytest.mark.asyncio
async def test_lara_networkle_graph_relationships(
    lara_employee: LaraTurn,
    lara_workspace: Principal,
    networkle_client,
    unique_id: str,
) -> None:
    await _seed_types(networkle_client, lara_workspace.headers, lara_employee.namespace)
    result1 = await lara_employee(
        _BRANCH,
        [
            *load_skills("networkle", "networkle-entities", "networkle-graph"),
            tool_call("networkle_list_relationship_types"),
            tool_call("networkle_create_entity", entity_type="organization", name=f"LinkSrc {unique_id}"),
            text_response("src"),
        ]
    )
    types = tool_json(result1.tool_results["networkle_list_relationship_types"])
    assert tool_count(types) >= 1
    type_id = tool_rows(types["items"])[0]["type_id"]
    assert isinstance(type_id, str)
    src_id = tool_json(tool_json(result1.tool_results["networkle_create_entity"])["entity"])["entity_id"]

    result2 = await lara_employee(
        _BRANCH,
        [
            *load_skills("networkle", "networkle-entities", "networkle-graph"),
            tool_call("networkle_create_entity", entity_type="organization", name=f"LinkDst {unique_id}"),
            text_response("dst"),
        ]
    )
    dst_id = tool_json(tool_json(result2.tool_results["networkle_create_entity"])["entity"])["entity_id"]

    result3 = await lara_employee(
        _BRANCH,
        [
            *load_skills("networkle", "networkle-entities", "networkle-graph"),
            tool_call(
                "networkle_create_relationship",
                source_entity_id=src_id,
                target_entity_id=dst_id,
                relationship_type=type_id,
            ),
            tool_call("networkle_list_relationships", entity_id=src_id),
            tool_call("networkle_entity_related", entity_id=src_id, direction="both"),
            tool_call("networkle_shortest_path", from_entity_id=src_id, to_entity_id=dst_id),
            text_response("graph ok"),
        ]
    )
    rel = tool_json(result3.tool_results["networkle_create_relationship"])
    relationship_id = tool_json(rel["relationship"])["relationship_id"]
    assert isinstance(tool_json(result3.tool_results["networkle_list_relationships"]).get("items"), list)
    assert isinstance(tool_json(result3.tool_results["networkle_entity_related"]).get("related"), dict)
    assert isinstance(tool_json(result3.tool_results["networkle_shortest_path"]).get("path"), dict)

    result4 = await lara_employee(
        _BRANCH,
        [
            *load_skills("networkle", "networkle-graph"),
            tool_call("networkle_delete_relationship", relationship_id=relationship_id),
            text_response("deleted"),
        ]
    )
    deleted_rel = tool_json(result4.tool_results["networkle_delete_relationship"])
    assert deleted_rel.get("relationship_id") == relationship_id
    assert deleted_rel.get("status") == "deleted"


@pytest.mark.asyncio
async def test_lara_networkle_activity_and_ops(
    lara_employee: LaraTurn,
    lara_workspace: Principal,
    networkle_client,
    unique_id: str,
) -> None:
    await _seed_types(networkle_client, lara_workspace.headers, lara_employee.namespace)
    result = await lara_employee(
        _BRANCH,
        [
            *load_skills("networkle", "networkle-entities", "networkle-ops"),
            tool_call(
                "networkle_create_activity_task",
                title=f"Activity {unique_id}",
                description="from lara e2e",
            ),
            tool_call("networkle_list_activity_tasks"),
            tool_call("networkle_list_suggests"),
            tool_call("networkle_knowledge_import_status"),
            text_response("ops ok"),
        ]
    )
    activity = tool_json(result.tool_results["networkle_create_activity_task"])
    assert isinstance(activity["work_item_id"], str) and activity["work_item_id"]
    assert isinstance(tool_json(result.tool_results["networkle_list_activity_tasks"]).get("items"), list)
    assert isinstance(tool_json(result.tool_results["networkle_list_suggests"]).get("items"), list)
    assert isinstance(
        tool_json(result.tool_results["networkle_knowledge_import_status"]).get("items"), list
    )
