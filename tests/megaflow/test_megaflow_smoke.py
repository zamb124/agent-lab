"""MegaFlow smoke: vertical slice end-to-end с concurrency ladder и метриками.

Покрытие в срезе: batch read/list capabilities по всем namespaces, files roundtrip,
builtin tools, interrupt chain (ask_user + hitl) — через реальный A2A на живом стеке.
"""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from core.worktracker.models import UserActor
from tests.megaflow.harness import build_megagraph, run_cohort

pytestmark = [pytest.mark.timeout(900, func_only=True)]

A2A_VERSION_HEADERS = {"A2A-Version": "1.0"}


def _smoke_batch_calls() -> list[tuple[str, dict]]:
    """Read/list invocations с высокой вероятностью успеха на живом стеке."""
    return [
        ("flow_state.get_user", {}),
        ("flow_state.get_messages", {}),
        ("flow_state.get_files", {}),
        ("wiki.list_namespaces", {}),
        ("wiki.list_tree", {}),
        ("crm.list_entity_types", {}),
        ("crm.list_relationship_types", {}),
        ("crm.list_activity_tasks", {}),
        ("documents.list_catalog", {}),
        ("sync.list_channels", {}),
        ("rag.get_search_defaults", {}),
        ("worktracker.list_queues", {}),
        ("worktracker.list_boards", {}),
        ("worktracker.mine_summary", {}),
        ("files.list", {}),
        ("log.info", {"message": "megaflow smoke log"}),
    ]


def _files_roundtrip_calls(tag: str) -> list[tuple[str, dict]]:
    return [
        ("files.create", {
            "content": f"megaflow file content {tag}",
            "original_name": f"megaflow-{tag}.txt",
        }),
        ("text.count_tokens", {"text": f"megaflow tokens {tag}"}),
    ]


def _tools_batch_calls() -> list[tuple[str, dict]]:
    return [
        ("tools.calculator", {"expression": "2+2"}),
        ("tools.uuid_generate", {}),
    ]


async def _create_smoke_flow(
    flows_client: AsyncClient,
    *,
    auth_headers: dict[str, str],
    flow_id: str,
    queue_slug: str,
    tag: str,
) -> None:
    graph = build_megagraph(
        batch_specs=[
            ("batch_reads", _smoke_batch_calls()),
            ("batch_files", _files_roundtrip_calls(tag)),
            ("batch_tools", _tools_batch_calls()),
        ],
        interrupt_nodes=[
            ("ask_user_node", "ask_user", tag),
            ("hitl_node_code", "hitl", tag),
        ],
        hitl_queue_slug=queue_slug,
    )
    created = await flows_client.post(
        "/flows/api/v1/flows/",
        headers=auth_headers,
        json={"flow_id": flow_id, "name": f"megaflow smoke {tag}", **graph},
    )
    assert created.status_code == 200, created.text


async def test_megaflow_smoke_cohort_ladder(
    di,
    flows_client_http,
    sandbox_services,
    unique_id: str,
    system_user_id: str,
    auth_headers_system: dict[str, str],
) -> None:
    """Ladder 1 → 10: correctness + первые concurrency-метрики на живом стеке."""
    _ = sandbox_services
    queue_slug = f"mega-q-{unique_id}"
    queue = await di.work_item_service.create_queue(
        company_id="system",
        name=f"Megaflow {unique_id}",
        slug=queue_slug,
        creator=UserActor(user_id=system_user_id),
    )
    _ = await di.work_item_service.add_queue_member(
        company_id="system",
        work_queue_id=queue.work_queue_id,
        member=UserActor(user_id=system_user_id),
    )
    flow_id = f"megaflow_smoke_{unique_id}"
    await _create_smoke_flow(
        flows_client_http,
        auth_headers=auth_headers_system,
        flow_id=flow_id,
        queue_slug=queue_slug,
        tag=unique_id,
    )

    headers = {**A2A_VERSION_HEADERS, **auth_headers_system}
    reports = []
    for size in (1, 10, 50):
        report = await run_cohort(
            size=size,
            flows_base="http://127.0.0.1:9001",
            worktracker_base="http://127.0.0.1:9021",
            flow_id=flow_id,
            run_tag=f"{unique_id}-s{size}",
            headers=headers,
            timeout_seconds=600.0,
        )
        reports.append(report)

    print("\n=== MEGAFLOW SMOKE METRICS ===")
    for report in reports:
        print(report.summary())
    for report in reports:
        summary = report.summary()
        assert summary["failed"] == 0, summary
        assert summary["completed"] == report.size, summary
        assert summary["hitl_distinct_items"] == report.size
        assert summary["ask_user_resumes"] == report.size
