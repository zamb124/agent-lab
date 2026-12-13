"""Lara Networkle (CRM) E2E: MockLLM loads skills and exercises CRM employee tools via run_flow."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.services.platform_assistant_skills import (
    LARA_PLATFORM_SKILL_ROOTS,
)
from apps.flows.src.state import ExecutionState
from core.clients.llm.mock import MockLLM, MockLLMQueuedResponse
from core.context import clear_context, get_context, set_context
from core.context.job_context import build_job_context
from core.identity.flow_employee import ensure_flow_employee, flow_employee_user_id
from core.models.identity_models import Company, User
from tests.fixtures.crm_test_setup import ensure_crm_namespace, ensure_entity_type_in_namespace
from tests.flows.agent_skills_harness import (
    captured_tool_names,
    load_skills,
    require_lara_flow,
    seed_lara_skills,
    text_response,
    tool_call,
    tool_json,
)
from tests.flows.durable_runtime_harness import run_flow

pytestmark = [
    pytest.mark.usefixtures("app", "crm_service"),
    pytest.mark.timeout(180, func_only=True),
]

MockLLMQueue = Callable[[list[MockLLMQueuedResponse]], MockLLM]
_BRANCH = "crm"


@contextmanager
def _employee_context(
    employee_user: User,
    company: Company,
    *,
    namespace: str,
) -> Iterator[None]:
    previous = get_context()
    ctx = build_job_context(
        company=company,
        user=employee_user,
        host="",
        trace_id="lara-networkle-skills-runtime",
        session_id="lara-networkle-skills",
        channel="a2a",
    )
    set_context(ctx.model_copy(update={"active_namespace": namespace}))
    try:
        yield
    finally:
        if previous is None:
            clear_context()
        else:
            set_context(previous)


def _lara_state(*, unique_id: str, user_id: str, suffix: str = "") -> ExecutionState:
    context_id = f"lara-crm-{unique_id}{suffix}"
    return ExecutionState(
        task_id=f"task-crm-{unique_id}{suffix}",
        context_id=context_id,
        user_id=user_id,
        session_id=f"lara:{context_id}",
        branch_id=_BRANCH,
        content=f"networkle runtime {unique_id}{suffix}",
    )


async def _run_lara(di: FlowsDi, *, state: ExecutionState) -> ExecutionState:
    flow = await require_lara_flow(di, branch_id=_BRANCH)
    main_node = flow.nodes["main"]
    assert getattr(main_node, "agent_skill_ids", None) == list(LARA_PLATFORM_SKILL_ROOTS)
    tool_names = {tool.name for tool in await main_node.get_tools(state)}
    assert "load_agent_skill" in tool_names
    assert "crm_search_entities" not in tool_names
    return await run_flow(
        di=di,
        flow=flow,
        state=state,
    )


async def _prepare_employee(
    *,
    frontend_di,
    crm_client,
    auth_headers_system: dict[str, str],
    unique_id: str,
    flow_suffix: str,
) -> tuple[User, Company, str, str]:
    flow_id = f"lara_crm_{flow_suffix}_{unique_id}"
    company = await Company.get("system")
    assert company is not None
    employee = await ensure_flow_employee(
        frontend_di.authz_service,
        flow_id=flow_id,
        company_id="system",
        name=f"Lara CRM {flow_suffix}",
        roles=["member"],
        curator_user_ids=["system"],
    )
    employee_user_id = flow_employee_user_id(flow_id)
    namespace = f"lara_crm_{flow_suffix}_{unique_id}"
    await ensure_crm_namespace(crm_client, auth_headers_system, namespace)
    for type_id, type_name in (
        ("organization", "Организация"),
        ("note", "Заметка"),
        ("task", "Задача"),
    ):
        await ensure_entity_type_in_namespace(
            crm_client,
            auth_headers_system,
            type_id,
            type_name,
            namespace,
        )
    return employee, company, employee_user_id, namespace


@pytest.mark.asyncio
async def test_lara_networkle_unlock_skills(
    di: FlowsDi,
    flows_service,
    frontend_di,
    crm_client,
    auth_headers_system: dict[str, str],
    mock_llm_with_queue: MockLLMQueue,
    mock_llm_capture,
    unique_id: str,
) -> None:
    _ = flows_service
    employee, company, employee_user_id, namespace = await _prepare_employee(
        frontend_di=frontend_di,
        crm_client=crm_client,
        auth_headers_system=auth_headers_system,
        unique_id=unique_id,
        flow_suffix="unlock",
    )
    _ = mock_llm_with_queue(
        [
            *load_skills(
                "networkle",
                "crm-entities",
                "crm-notes",
                "crm-graph",
                "crm-ops",
                "work-items",
                "team-directory",
            ),
            text_response("networkle skills ready"),
        ]
    )
    state = _lara_state(unique_id=unique_id, user_id=employee_user_id, suffix="-unlock")
    with _employee_context(employee, company, namespace=namespace):
        await seed_lara_skills(di)
        result = await _run_lara(di, state=state)

    assert result.interrupt is None
    calls = await mock_llm_capture()
    assert "crm_search_entities" not in captured_tool_names(calls[0])
    unlocked = set().union(*(captured_tool_names(call) for call in calls))
    for tool_name in (
        "crm_search_entities",
        "crm_update_entity",
        "crm_list_notes",
        "crm_apply_analysis_draft",
        "crm_list_relationships",
        "crm_list_suggests",
        "crm_create_activity_task",
        "work_item_get",
        "team_resolve_user",
    ):
        assert tool_name in unlocked


@pytest.mark.asyncio
async def test_lara_networkle_entity_update_delete(
    di: FlowsDi,
    flows_service,
    frontend_di,
    crm_client,
    auth_headers_system: dict[str, str],
    mock_llm_with_queue: MockLLMQueue,
    unique_id: str,
) -> None:
    _ = flows_service
    employee, company, employee_user_id, namespace = await _prepare_employee(
        frontend_di=frontend_di,
        crm_client=crm_client,
        auth_headers_system=auth_headers_system,
        unique_id=unique_id,
        flow_suffix="entity",
    )
    org_name = f"Org {unique_id}"
    _ = mock_llm_with_queue(
        [
            *load_skills("networkle", "crm-entities"),
            tool_call(
                "crm_create_entity",
                entity_type="organization",
                name=org_name,
                description=f"desc {unique_id}",
            ),
            text_response("created"),
        ]
    )
    state1 = _lara_state(unique_id=unique_id, user_id=employee_user_id, suffix="-e1")
    with _employee_context(employee, company, namespace=namespace):
        await seed_lara_skills(di)
        result1 = await _run_lara(di, state=state1)

    assert result1.interrupt is None
    created = tool_json(result1.tool_results["crm_create_entity"])
    entity_id = created["entity"]["entity_id"]
    assert isinstance(entity_id, str) and entity_id

    updated_name = f"Org updated {unique_id}"
    _ = mock_llm_with_queue(
        [
            *load_skills("networkle", "crm-entities"),
            tool_call("crm_get_entity", entity_id=entity_id),
            tool_call("crm_update_entity", entity_id=entity_id, name=updated_name),
            tool_call("crm_delete_entity", entity_id=entity_id),
            text_response("entity lifecycle done"),
        ]
    )
    state2 = _lara_state(unique_id=unique_id, user_id=employee_user_id, suffix="-e2")
    with _employee_context(employee, company, namespace=namespace):
        result2 = await _run_lara(di, state=state2)

    assert result2.interrupt is None
    got = tool_json(result2.tool_results["crm_get_entity"])
    assert isinstance(got.get("entity"), dict)
    updated = tool_json(result2.tool_results["crm_update_entity"])
    assert updated["entity"]["name"] == updated_name
    deleted = tool_json(result2.tool_results["crm_delete_entity"])
    assert deleted.get("entity_id") == entity_id


@pytest.mark.asyncio
async def test_lara_networkle_note_list_and_discard_draft_path(
    di: FlowsDi,
    flows_service,
    frontend_di,
    crm_client,
    auth_headers_system: dict[str, str],
    mock_llm_with_queue: MockLLMQueue,
    unique_id: str,
) -> None:
    """Create note via entity API path (confirm-first skipped) + list_notes + discard empty draft."""
    _ = flows_service
    employee, company, employee_user_id, namespace = await _prepare_employee(
        frontend_di=frontend_di,
        crm_client=crm_client,
        auth_headers_system=auth_headers_system,
        unique_id=unique_id,
        flow_suffix="notes",
    )
    # note_date default = UTC calendar day (crm.mdc); local date.today() drifts near midnight.
    today = datetime.now(UTC).date().isoformat()
    note_name = f"Note {unique_id}"
    _ = mock_llm_with_queue(
        [
            *load_skills("networkle", "crm-notes", "crm-entities"),
            tool_call(
                "crm_create_entity",
                entity_type="note",
                name=note_name,
                description=f"body {unique_id}",
            ),
            tool_call("crm_list_notes", date_from=today, date_to=today),
            text_response("notes listed"),
        ]
    )
    state = _lara_state(unique_id=unique_id, user_id=employee_user_id, suffix="-n1")
    with _employee_context(employee, company, namespace=namespace):
        await seed_lara_skills(di)
        result = await _run_lara(di, state=state)

    assert result.interrupt is None
    created = tool_json(result.tool_results["crm_create_entity"])
    note_id = created["entity"]["entity_id"]
    listed = tool_json(result.tool_results["crm_list_notes"])
    assert listed["count"] >= 1
    assert any(
        isinstance(row, dict) and row.get("entity_id") == note_id for row in listed["items"]
    )

    _ = mock_llm_with_queue(
        [
            *load_skills("networkle", "crm-notes"),
            tool_call("crm_discard_analysis_draft", note_id=note_id),
            text_response("discard attempted"),
        ]
    )
    state2 = _lara_state(unique_id=unique_id, user_id=employee_user_id, suffix="-n2")
    with _employee_context(employee, company, namespace=namespace):
        result2 = await _run_lara(di, state=state2)

    assert result2.interrupt is None
    discarded = tool_json(result2.tool_results["crm_discard_analysis_draft"])
    assert discarded.get("note_id") == note_id
    assert discarded.get("status") == "draft_discarded"


@pytest.mark.asyncio
async def test_lara_networkle_graph_relationships(
    di: FlowsDi,
    flows_service,
    frontend_di,
    crm_client,
    auth_headers_system: dict[str, str],
    mock_llm_with_queue: MockLLMQueue,
    unique_id: str,
) -> None:
    _ = flows_service
    employee, company, employee_user_id, namespace = await _prepare_employee(
        frontend_di=frontend_di,
        crm_client=crm_client,
        auth_headers_system=auth_headers_system,
        unique_id=unique_id,
        flow_suffix="graph",
    )
    _ = mock_llm_with_queue(
        [
            *load_skills("networkle", "crm-entities", "crm-graph"),
            tool_call("crm_list_relationship_types"),
            tool_call("crm_create_entity", entity_type="organization", name=f"LinkSrc {unique_id}"),
            text_response("src"),
        ]
    )
    state1 = _lara_state(unique_id=unique_id, user_id=employee_user_id, suffix="-g1")
    with _employee_context(employee, company, namespace=namespace):
        await seed_lara_skills(di)
        result1 = await _run_lara(di, state=state1)

    assert result1.interrupt is None
    types = tool_json(result1.tool_results["crm_list_relationship_types"])
    assert types["count"] >= 1
    type_id = types["items"][0]["type_id"]
    assert isinstance(type_id, str)
    src_id = tool_json(result1.tool_results["crm_create_entity"])["entity"]["entity_id"]

    _ = mock_llm_with_queue(
        [
            *load_skills("networkle", "crm-entities", "crm-graph"),
            tool_call("crm_create_entity", entity_type="organization", name=f"LinkDst {unique_id}"),
            text_response("dst"),
        ]
    )
    state2 = _lara_state(unique_id=unique_id, user_id=employee_user_id, suffix="-g2")
    with _employee_context(employee, company, namespace=namespace):
        result2 = await _run_lara(di, state=state2)
    dst_id = tool_json(result2.tool_results["crm_create_entity"])["entity"]["entity_id"]

    _ = mock_llm_with_queue(
        [
            *load_skills("networkle", "crm-entities", "crm-graph"),
            tool_call(
                "crm_create_relationship",
                source_entity_id=src_id,
                target_entity_id=dst_id,
                relationship_type=type_id,
            ),
            tool_call("crm_list_relationships", entity_id=src_id),
            tool_call("crm_entity_related", entity_id=src_id, direction="both"),
            tool_call("crm_shortest_path", from_entity_id=src_id, to_entity_id=dst_id),
            text_response("graph ok"),
        ]
    )
    state3 = _lara_state(unique_id=unique_id, user_id=employee_user_id, suffix="-g3")
    with _employee_context(employee, company, namespace=namespace):
        result3 = await _run_lara(di, state=state3)

    assert result3.interrupt is None
    rel = tool_json(result3.tool_results["crm_create_relationship"])
    relationship_id = rel["relationship"]["relationship_id"]
    assert isinstance(tool_json(result3.tool_results["crm_list_relationships"]).get("items"), list)
    assert isinstance(tool_json(result3.tool_results["crm_entity_related"]).get("related"), dict)
    assert isinstance(tool_json(result3.tool_results["crm_shortest_path"]).get("path"), dict)

    _ = mock_llm_with_queue(
        [
            *load_skills("networkle", "crm-graph"),
            tool_call("crm_delete_relationship", relationship_id=relationship_id),
            text_response("deleted"),
        ]
    )
    state4 = _lara_state(unique_id=unique_id, user_id=employee_user_id, suffix="-g4")
    with _employee_context(employee, company, namespace=namespace):
        result4 = await _run_lara(di, state=state4)
    assert result4.interrupt is None
    deleted_rel = tool_json(result4.tool_results["crm_delete_relationship"])
    assert deleted_rel.get("relationship_id") == relationship_id
    assert deleted_rel.get("status") == "deleted"


@pytest.mark.asyncio
async def test_lara_networkle_activity_and_ops(
    di: FlowsDi,
    flows_service,
    frontend_di,
    crm_client,
    auth_headers_system: dict[str, str],
    mock_llm_with_queue: MockLLMQueue,
    unique_id: str,
) -> None:
    _ = flows_service
    employee, company, employee_user_id, namespace = await _prepare_employee(
        frontend_di=frontend_di,
        crm_client=crm_client,
        auth_headers_system=auth_headers_system,
        unique_id=unique_id,
        flow_suffix="ops",
    )
    _ = mock_llm_with_queue(
        [
            *load_skills("networkle", "crm-entities", "crm-ops"),
            tool_call(
                "crm_create_activity_task",
                title=f"Activity {unique_id}",
                description="from lara e2e",
            ),
            tool_call("crm_list_activity_tasks"),
            tool_call("crm_list_suggests"),
            tool_call("crm_knowledge_import_status"),
            text_response("ops ok"),
        ]
    )
    state = _lara_state(unique_id=unique_id, user_id=employee_user_id, suffix="-ops")
    with _employee_context(employee, company, namespace=namespace):
        await seed_lara_skills(di)
        result = await _run_lara(di, state=state)

    assert result.interrupt is None
    activity = tool_json(result.tool_results["crm_create_activity_task"])
    assert isinstance(activity["work_item_id"], str) and activity["work_item_id"]
    assert isinstance(tool_json(result.tool_results["crm_list_activity_tasks"]).get("items"), list)
    assert isinstance(tool_json(result.tool_results["crm_list_suggests"]).get("items"), list)
    assert isinstance(
        tool_json(result.tool_results["crm_knowledge_import_status"]).get("items"), list
    )
