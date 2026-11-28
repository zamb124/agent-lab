"""Client-tool dispatch index: Redis-проекция parked-волн для device-routing.

Покрывает семантику индекса на реальном Redis тест-стека:
mark/list/claim первым-wins/release только владельцем/clear/self-heal протухших ссылок.
Канон: индекс — ephemeral проекция, durable truth — interrupt в ExecutionState.
"""

from __future__ import annotations

import pytest

from apps.flows.src.services.client_tool_dispatch import (
    ClientToolDispatchStore,
    ClientToolPendingCall,
    ClientToolPendingRecord,
)
from core.clients.redis_client import RedisClient
from core.config import get_settings


def _record(task_id: str, *, user_id: str = "u1", company_id: str = "c1") -> ClientToolPendingRecord:
    return ClientToolPendingRecord(
        task_id=task_id,
        context_id=f"ctx-{task_id}",
        session_id=f"flow-a:ctx-{task_id}",
        flow_id="flow-a",
        user_id=user_id,
        company_id=company_id,
        question="Выполнить на компьютере?",
        calls=[
            ClientToolPendingCall(
                tool_call_id=f"call-{task_id}",
                name="local_read",
                arguments={"path": "a.txt"},
                node_id="main",
            )
        ],
        created_at="2026-01-01T00:00:00+00:00",
    )


@pytest.fixture
async def store():
    redis = RedisClient(get_settings().database.redis_url)
    try:
        yield ClientToolDispatchStore(redis, ttl_seconds=60)
    finally:
        await redis.close()


@pytest.fixture
async def clean(store):
    yield store
    # тестовые ключи короткоживущие (ttl=60) — явная очистка не обязательна


@pytest.mark.asyncio
async def test_mark_and_list_pending(store):
    record = _record("t-mark")
    await store.mark_pending(record)
    items = await store.list_pending(company_id="c1", user_id="u1")
    assert any(r.task_id == "t-mark" for r in items)
    fetched = await store.get_pending("t-mark")
    assert fetched is not None
    assert fetched.calls[0].name == "local_read"
    assert fetched.calls[0].arguments == {"path": "a.txt"}
    await store.clear_pending("t-mark")


@pytest.mark.asyncio
async def test_list_is_scoped_per_user_and_company(store):
    await store.mark_pending(_record("t-scope-u1", user_id="u1", company_id="c1"))
    await store.mark_pending(_record("t-scope-u2", user_id="u2", company_id="c1"))
    await store.mark_pending(_record("t-scope-c2", user_id="u1", company_id="c2"))
    mine = {r.task_id for r in await store.list_pending(company_id="c1", user_id="u1")}
    assert "t-scope-u1" in mine
    assert "t-scope-u2" not in mine
    assert "t-scope-c2" not in mine
    for t in ("t-scope-u1", "t-scope-u2", "t-scope-c2"):
        await store.clear_pending(t)


@pytest.mark.asyncio
async def test_claim_first_wins(store):
    await store.mark_pending(_record("t-claim"))
    first = await store.claim("t-claim", device_name="macbook-a")
    second = await store.claim("t-claim", device_name="macbook-b")
    same = await store.claim("t-claim", device_name="macbook-a")
    assert first is True
    assert second is False
    assert same is False  # claim уже держится — повторный NX не проходит даже владельцем
    assert await store.claimed_device("t-claim") == "macbook-a"
    await store.clear_pending("t-claim")


@pytest.mark.asyncio
async def test_release_only_by_owner(store):
    await store.mark_pending(_record("t-release"))
    assert await store.claim("t-release", device_name="macbook-a") is True
    assert await store.release_claim("t-release", device_name="intruder") is False
    assert await store.claimed_device("t-release") == "macbook-a"
    assert await store.release_claim("t-release", device_name="macbook-a") is True
    assert await store.claimed_device("t-release") is None
    # после release волна снова доступна для claim — retry-путь
    assert await store.claim("t-release", device_name="macbook-b") is True
    await store.clear_pending("t-release")


@pytest.mark.asyncio
async def test_clear_removes_record_and_claim(store):
    await store.mark_pending(_record("t-clear"))
    assert await store.claim("t-clear", device_name="macbook-a") is True
    await store.clear_pending("t-clear")
    assert await store.get_pending("t-clear") is None
    assert await store.claimed_device("t-clear") is None
    items = await store.list_pending(company_id="c1", user_id="u1")
    assert all(r.task_id != "t-clear" for r in items)


@pytest.mark.asyncio
async def test_list_self_heals_stale_user_links(store):
    # Симулируем протухший task-key при живой ссылке в user-set: чтение обязано отчистить ссылку.
    await store.mark_pending(_record("t-heal"))
    redis = store._redis
    await redis.delete(store._task_key("t-heal"))
    items = await store.list_pending(company_id="c1", user_id="u1")
    assert all(r.task_id != "t-heal" for r in items)
    remaining = await redis.smembers(store._user_key("c1", "u1"))
    assert "t-heal" not in remaining
