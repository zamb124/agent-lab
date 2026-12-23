"""Тесты API и сервиса platform tool tag groups."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from apps.flows.src.models.tool_tag_group import ToolTagGroup, ToolTagGroupDescribeResult
from apps.flows.src.services.tool_tag_group_service import ToolTagGroupService
from apps.flows.src.tasks.task_names import TASK_TOOL_TAG_GROUPS_DESCRIBE_TICK
from apps.flows.src.tasks.tool_tag_groups_tasks import tool_tag_groups_describe_tick
from core.ai.router_flow import ProxyScope, ProxyTurn
from core.ai.router_routes import FlowPoolGrant
from core.context import get_context
from core.identity.system_bootstrap import load_system_admin_membership
from core.models.identity_models import SYSTEM_COMPANY_ID
from tests.fixtures.llm_runtime import make_test_llm_runtime
from tests.flows.fixtures.taskiq import worker_context


@pytest.mark.asyncio
async def test_list_tool_tag_groups_empty(client, di, unique_id):
    tag = f"empty_{unique_id}"
    response = await client.get("/flows/api/v1/tools/tag-groups?limit=200&offset=0")
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["items"], list)
    assert all(item["tag"] != tag for item in body["items"])


@pytest.mark.asyncio
async def test_list_tool_tag_groups_returns_stored(client, di, unique_id):
    tag = f"math_{unique_id}"
    record = ToolTagGroup(
        tag=tag,
        description_ru="Математика",
        description_en="Math",
        content_hash="abc",
        updated_at=datetime.now(timezone.utc),
    )
    await ToolTagGroup.set(record)
    response = await client.get("/flows/api/v1/tools/tag-groups?limit=200&offset=0")
    assert response.status_code == 200
    body = response.json()
    match = next((item for item in body["items"] if item["tag"] == tag), None)
    assert match is not None
    assert match["description_ru"] == "Математика"
    assert match["description_en"] == "Math"


@pytest.mark.asyncio
async def test_describe_skips_unchanged_hash(di, monkeypatch):
    service = di.tool_tag_group_service
    tools_by_tag = service._collect_builtin_tools_by_tag()
    assert "misc" in tools_by_tag
    misc_tools = tools_by_tag["misc"]
    content_hash = service._content_hash(misc_tools)
    await ToolTagGroup.set(
        ToolTagGroup(
            tag="misc",
            description_ru="старое",
            description_en="old",
            content_hash=content_hash,
            updated_at=datetime.now(timezone.utc),
        )
    )

    async def _fail_llm(*_args, **_kwargs):
        raise AssertionError("LLM must not be called when content_hash matches")

    monkeypatch.setattr(service, "_describe_tag_with_llm", _fail_llm)

    monkeypatch.setattr(
        service,
        "_collect_builtin_tools_by_tag",
        lambda: {"misc": misc_tools},
    )

    stats = await service.describe_all_platform_tags(job_id="tick")
    assert stats.tags_total == 1
    assert stats.tags_skipped == 1
    assert stats.tags_updated == 0


@pytest.mark.asyncio
async def test_catalog_tick_is_system_scoped_and_skips_unchanged_entries(di, monkeypatch, unique_id):
    _, admin = await load_system_admin_membership()
    service = di.tool_tag_group_service
    tag = f"tag_{unique_id}"
    tools = [("calculator", "Math expressions")]
    monkeypatch.setattr(service, "_collect_builtin_tools_by_tag", lambda: {tag: tools, tag + "_2": tools})
    turns = []

    async def chat(prompt, *, response_model, flow_turn):
        assert response_model is ToolTagGroupDescribeResult
        assert "calculator: Math expressions" in prompt and "flow_ids" not in prompt
        assert isinstance(flow_turn, ProxyTurn)
        assert flow_turn.company_id == SYSTEM_COMPANY_ID and flow_turn.initiator == admin.user_id
        assert flow_turn.scope == ProxyScope(kind="tool_catalog", namespace="default", resource_id="tool_tag_groups")
        turns.append(flow_turn.request_digest)
        return response_model(description_ru="Счёт и формулы", description_en="Calc and formulas")

    def make_client(resolved):
        return SimpleNamespace(chat=chat)

    monkeypatch.setattr(di.llm_runtime, "client_from_ai_model", make_client)
    task = worker_context(task_name=TASK_TOOL_TAG_GROUPS_DESCRIBE_TICK.name, task_id=unique_id, labels={})
    initial = get_context()
    invoke = tool_tag_groups_describe_tick.original_func
    with pytest.raises(ValueError, match="platform job"):
        await invoke(task, di=di, company_id="other")
    assert not turns
    first = await invoke(task, di=di)
    assert first["tags_updated"] == 2
    assert get_context() is initial
    second = await invoke(task, di=di)
    assert second["tags_updated"] == 0 and second["tags_skipped"] == 2
    assert len(turns) == len(set(turns)) == 2
    stored = await ToolTagGroup.get(tag)
    assert stored and stored.description_ru == "Счёт и формулы" and stored.description_en == "Calc and formulas"
    assert stored.content_hash == service._content_hash(tools)


def test_tool_catalog_grant_rejects_tenant_ownership():
    with pytest.raises(ValueError, match="system company"):
        FlowPoolGrant(
            company_id="other", user_id="user", project_id="catalog", egress="direct",
            proxy_scope=ProxyScope(kind="tool_catalog", namespace="default", resource_id="tool_tag_groups"),
        )


@pytest.mark.asyncio
async def test_content_hash_stable_order():
    service = ToolTagGroupService(make_test_llm_runtime())
    a = service._content_hash([("a", "1"), ("b", "2")])
    b = service._content_hash([("a", "1"), ("b", "2")])
    c = service._content_hash([("b", "2"), ("a", "1")])
    assert a == b
    assert a != c
