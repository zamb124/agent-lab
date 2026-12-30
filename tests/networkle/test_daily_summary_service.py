from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date

import pytest

import apps.networkle.services.entity_service as entity_service_module
from apps.networkle.config import get_networkle_settings
from apps.networkle.di import NetworkleDi
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.models.relationship import Relationship
from apps.networkle.models.task import NetworkleTask
from apps.networkle.services.daily_summary_cache_service import DailySummaryCacheService
from apps.networkle.services.entity_service import SUMMARY_ALL_NAMESPACES_TASK_KEY, EntityService
from core.clients.a2a_client import A2AClientError
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.context import require_context, set_context
from core.di import open_di
from core.di.kit import ProcessIdentity
from core.events.contract import PlatformEvent
from core.files.urls import resolve_files_route_segment
from core.i18n.service import t
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.realtime.submit import (
    bind_local_event_ingest,
    local_event_ingest_bound,
    unbind_local_event_ingest,
)
from core.test_scope import LOG_TEST_SCOPE
from core.types import JsonObject, parse_json_object, require_json_object
from core.utils.time import format_instant
from tests.fixtures.networkle_a2a import networkle_skill_endpoint, resume_networkle_skill

pytestmark = pytest.mark.no_networkle_http


def _a2a_task(*data: JsonObject) -> JsonObject:
    artifacts: list[JsonObject] = [
        {"artifactId": f"a{index}", "parts": [{"data": payload}]}
        for index, payload in enumerate(data)
    ]
    task: JsonObject = {
        "id": "summary",
        "contextId": "networkle",
        "status": {"state": "TASK_STATE_COMPLETED"},
        "artifacts": list(artifacts),
    }
    return task


def _set_test_context() -> None:
    set_context(
        Context(
            user=User(user_id="u-1", name="Tester"),
            active_company=Company(company_id="c-1", name="Company"),
            channel="test",
        )
    )


_SUMMARY_DATE = "2026-03-28"


def _bind_summary_company(company_id: str, user_id: str) -> None:
    set_context(
        Context(
            user=User(user_id=user_id, name="Tester"),
            active_company=Company(company_id=company_id, name="Company"),
            channel="test",
        )
    )


async def _create_summary_note(
    company_id: str,
    user_id: str,
    entity_id: str,
    *,
    name: str = "n1",
    description: str = "d",
    tags: list[str] | None = None,
    namespace: str = "default",
    note_date: date | None = None,
) -> None:
    await NetworkleEntity.create(
        NetworkleEntity(
            entity_id=entity_id,
            company_id=company_id,
            user_id=user_id,
            entity_type="note",
            name=name,
            description=description,
            tags=tags or [],
            namespace=namespace,
            note_date=note_date or date.fromisoformat(_SUMMARY_DATE),
            attributes={"ai_analysis_applied_at": "2026-01-01T00:00:00+00:00"},
        )
    )


async def _cleanup_summary_enqueue(
    company_id: str,
    entity_id: str,
    cache: DailySummaryCacheService,
) -> None:
    await cache.clear_revalidating(
        company_id=company_id,
        namespace=None,
        date_str=_SUMMARY_DATE,
    )
    await cache.release_rebuild_lock(
        company_id=company_id,
        namespace=None,
        date_str=_SUMMARY_DATE,
    )
    redis = RedisClient(get_settings().database.redis_url)
    _ = await redis.delete(
        DailySummaryCacheService._state_key(company_id, None, _SUMMARY_DATE)
    )
    _ = await NetworkleEntity.delete_returning(entity_id)
    tasks = await NetworkleTask.list_namespace_unordered(
        company_id,
        SUMMARY_ALL_NAMESPACES_TASK_KEY,
        "daily_summary",
    )
    for task in tasks:
        _ = await NetworkleTask.delete_by_id(task.task_id)


def _capture_enqueue_dates(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    recorded: list[object] = []

    async def record_enqueue(*_args: object, **kwargs: object) -> None:
        recorded.append(kwargs.get("date_str"))

    monkeypatch.setattr(entity_service_module, "enqueue", record_enqueue)
    return recorded


def _capture_enqueue_period(monkeypatch: pytest.MonkeyPatch) -> list[tuple[object, object]]:
    recorded: list[tuple[object, object]] = []

    async def record_enqueue(*_args: object, **kwargs: object) -> None:
        recorded.append((kwargs.get("date_from"), kwargs.get("date_to")))

    monkeypatch.setattr(entity_service_module, "enqueue", record_enqueue)
    return recorded


async def _cleanup_period_enqueue(
    company_id: str,
    cache: DailySummaryCacheService,
    date_from: str,
    date_to: str,
) -> None:
    await cache.clear_period_revalidating(
        company_id=company_id,
        namespace=None,
        date_from=date_from,
        date_to=date_to,
    )
    redis = RedisClient(get_settings().database.redis_url)
    _ = await redis.delete(
        DailySummaryCacheService._period_state_key(company_id, None, date_from, date_to)
    )
    tasks = await NetworkleTask.list_namespace_unordered(
        company_id,
        SUMMARY_ALL_NAMESPACES_TASK_KEY,
        "period_summary",
    )
    for task in tasks:
        _ = await NetworkleTask.delete_by_id(task.task_id)


@asynccontextmanager
async def _local_platform_events(published: list[str] | None = None) -> AsyncIterator[None]:
    async def accept(event: PlatformEvent) -> PlatformEvent:
        if published is not None:
            published.append(event.type)
        return event

    bound_here = not local_event_ingest_bound()
    if bound_here:
        bind_local_event_ingest(accept)
    try:
        yield
    finally:
        if bound_here:
            unbind_local_event_ingest()


async def _clear_summary_state(
    cache: DailySummaryCacheService,
    company_id: str,
    namespace: str | None,
    date_str: str,
) -> None:
    await cache.clear_revalidating(
        company_id=company_id,
        namespace=namespace,
        date_str=date_str,
    )
    redis = RedisClient(get_settings().database.redis_url)
    _ = await redis.delete(
        DailySummaryCacheService._state_key(company_id, namespace, date_str)
    )


async def _stored_note_source_version(entity_id: str) -> dict[str, str | int | None]:
    note = await NetworkleEntity.get(entity_id)
    if note is None:
        raise RuntimeError(f"summary note {entity_id} was not stored")
    return {"notes_count": 1, "max_updated_at": format_instant(note.updated_at)}


def _period_partials(raw: JsonObject) -> list[JsonObject]:
    params = raw.get("params")
    if not isinstance(params, dict):
        raise ValueError("skill request params must be an object")
    message = require_json_object(params.get("message"), "message")
    parts = message["parts"]
    assert isinstance(parts, list) and len(parts) == 1
    text = require_json_object(parts[0], "part")["text"]
    assert isinstance(text, str)
    return [parse_json_object(line, "period partial") for line in text.split("\n")]


@asynccontextmanager
async def _networkle_skill_service(
    monkeypatch: pytest.MonkeyPatch,
    skill_data: JsonObject,
    seen: list[JsonObject] | None = None,
) -> AsyncIterator[EntityService]:
    async with _networkle_graph() as di, networkle_skill_endpoint(monkeypatch, skill_data, seen):
        yield di.entity_service


@asynccontextmanager
async def _networkle_graph() -> AsyncIterator[NetworkleDi]:
    async with open_di(
        NetworkleDi,
        settings=get_networkle_settings(),
        identity=ProcessIdentity(
            service_name="networkle",
            files_route_segment=resolve_files_route_segment("networkle"),
        ),
        database="networkle_url",
    ) as di:
        yield di


def _summary_service(
    di: NetworkleDi,
    *,
    cache: DailySummaryCacheService,
) -> EntityService:
    base = di.entity_service
    return EntityService(
        rag=base._rag,
        rerank_score_cache=base._rerank_score_cache,
        namespace_service=base._namespace_service,
        attachment_service=base._attachment_service,
        a2a_client=base._a2a_client,
        daily_summary_cache_service=cache,
        daily_summary_artifact_service=base._daily_summary_artifact_service,
        user_person_service=base._user_person_service,
        authz=base._authz,
        entity_access=base._entity_access,
        networkle_work_item_service=base._networkle_work_item_service,
    )


@asynccontextmanager
async def _service_with_redis_cache() -> AsyncIterator[tuple[EntityService, DailySummaryCacheService]]:
    cache = DailySummaryCacheService(RedisClient(get_settings().database.redis_url))
    async with _networkle_graph() as di:
        yield _summary_service(di, cache=cache), cache


@pytest.mark.asyncio
async def test_enqueue_daily_summary_rebuild_deduplicates(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    user_id = f"user-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, user_id)
    await _create_summary_note(company_id, user_id, entity_id)
    recorded: list[object] = []

    async def record_enqueue(*_args: object, **kwargs: object) -> None:
        recorded.append(kwargs.get("extra_labels"))

    monkeypatch.setattr(entity_service_module, "enqueue", record_enqueue)
    async with _service_with_redis_cache() as (service, cache):
        try:
            first = await service.enqueue_daily_summary_rebuild(
                date_str=_SUMMARY_DATE,
                namespace=None,
            )
            second = await service.enqueue_daily_summary_rebuild(
                date_str=_SUMMARY_DATE,
                namespace=None,
            )
            tasks = await NetworkleTask.list_namespace_unordered(
                company_id,
                SUMMARY_ALL_NAMESPACES_TASK_KEY,
                "daily_summary",
            )
            assert first is True
            assert second is False
            assert len(recorded) == 1
            assert len(tasks) == 1
            assert tasks[0].payload.get("date_str") == _SUMMARY_DATE
        finally:
            await _cleanup_summary_enqueue(company_id, entity_id, cache)


@pytest.mark.asyncio
async def test_enqueue_daily_summary_rebuild_isolates_mock_llm_scope(
    monkeypatch: pytest.MonkeyPatch,
    platform_test_scope: str,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    user_id = f"user-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, user_id)
    await _create_summary_note(company_id, user_id, entity_id)
    recorded: list[object] = []

    async def record_enqueue(*_args: object, **kwargs: object) -> None:
        recorded.append(kwargs.get("extra_labels"))

    monkeypatch.setattr(entity_service_module, "enqueue", record_enqueue)
    async with _service_with_redis_cache() as (service, cache):
        try:
            first = await service.enqueue_daily_summary_rebuild(
                date_str=_SUMMARY_DATE,
                namespace=None,
            )
            assert first is True
            assert recorded == [{LOG_TEST_SCOPE: f"{platform_test_scope}:networkle_summary"}]
        finally:
            await _cleanup_summary_enqueue(company_id, entity_id, cache)


@pytest.mark.asyncio
async def test_rebuild_daily_summary_returns_stale_if_lock_busy(unique_id: str) -> None:
    company_id = f"sum-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, f"user-{unique_id}")
    async with _service_with_redis_cache() as (service, cache):
        await cache.set_state(
            company_id=company_id,
            namespace=None,
            date_str=_SUMMARY_DATE,
            state={
                "date": _SUMMARY_DATE,
                "summary": "cached",
                "source_version": {"notes_count": 1, "max_updated_at": "2026-03-28T10:00:00+00:00"},
                "revalidating": False,
            },
        )
        assert await cache.acquire_rebuild_lock(
            company_id=company_id,
            namespace=None,
            date_str=_SUMMARY_DATE,
        )
        try:
            payload = await service.rebuild_daily_summary(date_str=_SUMMARY_DATE, namespace=None)
            assert payload["revalidating"] is True
            assert payload["stale"] is True
            assert payload["summary"] == "cached"
        finally:
            await _cleanup_summary_enqueue(company_id, entity_id, cache)


@pytest.mark.asyncio
async def test_get_daily_summary_cached_miss_enqueues_rebuild(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    user_id = f"user-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, user_id)
    await _create_summary_note(company_id, user_id, entity_id)
    recorded = _capture_enqueue_dates(monkeypatch)
    async with _service_with_redis_cache() as (service, cache):
        try:
            payload = await service.get_daily_summary_cached(date_str=_SUMMARY_DATE, namespace=None)
            assert payload["revalidating"] is True
            assert payload["stale"] is True
            assert payload["summary"] == ""
            assert recorded == [_SUMMARY_DATE]
        finally:
            await _cleanup_summary_enqueue(company_id, entity_id, cache)


@pytest.mark.asyncio
async def test_get_daily_summary_cached_marks_stale_and_requeues(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    user_id = f"user-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, user_id)
    await _create_summary_note(company_id, user_id, entity_id)
    recorded = _capture_enqueue_dates(monkeypatch)
    async with _service_with_redis_cache() as (service, cache):
        await cache.set_state(
            company_id=company_id,
            namespace=None,
            date_str=_SUMMARY_DATE,
            state={
                "date": _SUMMARY_DATE,
                "summary": "old",
                "entities": [],
                "entity_links": [],
                "source_version": {"notes_count": 2, "max_updated_at": "2026-03-28T10:00:00+00:00"},
                "revalidating": False,
                "generated_at": "2026-03-28T10:01:00+00:00",
            },
        )
        try:
            payload = await service.get_daily_summary_cached(date_str=_SUMMARY_DATE, namespace=None)
            assert payload["summary"] == "old"
            assert payload["stale"] is True
            assert payload["revalidating"] is True
            assert recorded == [_SUMMARY_DATE]
        finally:
            await _cleanup_summary_enqueue(company_id, entity_id, cache)


@pytest.mark.asyncio
async def test_get_daily_summary_cached_force_rebuild_on_fresh_cache(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    user_id = f"user-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, user_id)
    await _create_summary_note(company_id, user_id, entity_id)
    source_version = await _stored_note_source_version(entity_id)
    recorded = _capture_enqueue_dates(monkeypatch)
    async with _service_with_redis_cache() as (service, cache):
        await cache.set_state(
            company_id=company_id,
            namespace=None,
            date_str=_SUMMARY_DATE,
            state={
                "date": _SUMMARY_DATE,
                "summary": "fresh summary",
                "entities": [],
                "entity_links": [],
                "source_version": source_version,
                "revalidating": False,
                "generated_at": "2026-03-28T11:01:00+00:00",
            },
        )
        try:
            payload = await service.get_daily_summary_cached(
                date_str=_SUMMARY_DATE,
                namespace=None,
                force_rebuild=True,
            )
            assert payload["summary"] == "fresh summary"
            assert payload["revalidating"] is True
            assert payload["stale"] is True
            assert recorded == [_SUMMARY_DATE]
        finally:
            await _cleanup_summary_enqueue(company_id, entity_id, cache)


@pytest.mark.asyncio
async def test_period_summary_artifact_without_workspace(unique_id: str) -> None:
    company_id = f"sum-{unique_id}"
    _bind_summary_company(company_id, f"user-{unique_id}")
    context = require_context().model_copy(update={"active_namespace": ""})
    _ = set_context(context)
    async with _networkle_graph() as di:
        artifacts = di.entity_service._daily_summary_artifact_service
        async with _local_platform_events():
            await artifacts.put_period_payload(
                company_id=company_id, namespace=None, date_from=_SUMMARY_DATE, date_to=_SUMMARY_DATE,
                payload={"summary": unique_id},
            )
        assert await artifacts.get_period_payload(
            company_id=company_id, namespace=None, date_from=_SUMMARY_DATE, date_to=_SUMMARY_DATE,
        ) == {"summary": unique_id}
        assert require_context().active_namespace == ""


@pytest.mark.asyncio
async def test_get_daily_summary_cached_empty_day_no_enqueue(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    _bind_summary_company(company_id, f"user-{unique_id}")
    recorded = _capture_enqueue_dates(monkeypatch)
    published: list[str] = []
    async with _service_with_redis_cache() as (service, cache):
        try:
            async with _local_platform_events(published):
                payload = await service.get_daily_summary_cached(
                    date_str=_SUMMARY_DATE,
                    namespace=None,
                )
            assert payload["revalidating"] is False
            assert payload["stale"] is False
            assert _SUMMARY_DATE in str(payload["summary"])
            assert recorded == []
            artifact = await service._daily_summary_artifact_service.get_daily_payload(
                company_id=company_id,
                namespace=None,
                date_str=_SUMMARY_DATE,
            )
            assert artifact is not None
            assert artifact["summary"] == f"За {_SUMMARY_DATE} заметок не найдено."
            assert "networkle/daily_summary/updated" in published
            stored = await cache.get_state(
                company_id=company_id,
                namespace=None,
                date_str=_SUMMARY_DATE,
            )
            assert stored is not None
            assert stored["summary"] == f"За {_SUMMARY_DATE} заметок не найдено."
        finally:
            await _clear_summary_state(cache, company_id, None, _SUMMARY_DATE)


@pytest.mark.asyncio
async def test_get_daily_summary_cached_hydrates_from_s3_when_redis_miss(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    user_id = f"user-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, user_id)
    await _create_summary_note(company_id, user_id, entity_id)
    source_version = await _stored_note_source_version(entity_id)
    recorded = _capture_enqueue_dates(monkeypatch)
    async with _service_with_redis_cache() as (service, cache):
        async with _local_platform_events():
            await service._daily_summary_artifact_service.put_daily_payload(
                company_id=company_id,
                namespace=None,
                date_str=_SUMMARY_DATE,
                payload={
                    "date": _SUMMARY_DATE,
                    "summary": "from s3",
                    "entities": ["Acme"],
                    "entity_links": [],
                    "source_version": source_version,
                    "generated_at": "2026-03-28T12:00:00+00:00",
                },
            )
        try:
            payload = await service.get_daily_summary_cached(
                date_str=_SUMMARY_DATE,
                namespace=None,
            )
            assert payload["summary"] == "from s3"
            assert payload["entities"] == ["Acme"]
            assert payload["entity_links"] == []
            assert payload["revalidating"] is False
            assert recorded == []
            stored = await cache.get_state(
                company_id=company_id,
                namespace=None,
                date_str=_SUMMARY_DATE,
            )
            assert stored is not None
            assert stored["summary"] == "from s3"
        finally:
            await _clear_summary_state(cache, company_id, None, _SUMMARY_DATE)
            _ = await NetworkleEntity.delete_returning(entity_id)


@pytest.mark.asyncio
async def test_get_period_summary_cached_long_period_clamps_to_max_days(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    _bind_summary_company(company_id, f"user-{unique_id}")
    monkeypatch.setattr(get_networkle_settings(), "period_summary_max_days", 1)
    recorded = _capture_enqueue_period(monkeypatch)
    async with _service_with_redis_cache() as (service, cache):
        try:
            payload = await service.get_period_summary_cached(
                date_from="2026-03-28",
                date_to="2026-03-29",
                namespace=None,
            )
            assert payload["date_from"] == "2026-03-29"
            assert payload["date_to"] == "2026-03-29"
            assert payload["period_truncated"] is True
            assert payload["requested_date_from"] == "2026-03-28"
            assert payload["requested_date_to"] == "2026-03-29"
            assert payload["requested_period_days"] == 2
            assert recorded == [("2026-03-29", "2026-03-29")]
        finally:
            await _cleanup_period_enqueue(company_id, cache, "2026-03-29", "2026-03-29")


@pytest.mark.asyncio
async def test_get_period_summary_cached_miss_enqueues_period_rebuild(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    _bind_summary_company(company_id, f"user-{unique_id}")
    recorded = _capture_enqueue_period(monkeypatch)
    async with _service_with_redis_cache() as (service, cache):
        try:
            payload = await service.get_period_summary_cached(
                date_from="2026-03-28",
                date_to="2026-03-29",
                namespace=None,
            )
            assert payload["revalidating"] is True
            assert payload["stale"] is True
            assert payload["summary"] == ""
            assert recorded == [("2026-03-28", "2026-03-29")]
        finally:
            await _cleanup_period_enqueue(company_id, cache, "2026-03-28", "2026-03-29")


@pytest.mark.asyncio
async def test_compute_period_summary_calls_merge_skill_for_range(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    _bind_summary_company(company_id, f"user-{unique_id}")
    seen: list[JsonObject] = []
    async with _networkle_skill_service(
        monkeypatch,
        {"summary": "Итог периода", "entities": ["Org"]},
        seen,
    ) as service:
        payload = await resume_networkle_skill(
            service.compute_period_summary,
            date_from="2026-03-28",
            date_to="2026-03-29",
            namespace=None,
        )
    assert payload["summary"] == "Итог периода"
    assert payload["entities"] == ["Org"]
    assert payload["date_from"] == "2026-03-28"
    assert payload["date_to"] == "2026-03-29"
    assert len(seen) == 1
    partials = _period_partials(seen[0])
    assert len(partials) == 2
    assert [partial["date"] for partial in partials] == ["2026-03-28", "2026-03-29"]


@pytest.mark.asyncio
async def test_compute_daily_summary_uses_structured_data_summary(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, f"user-{unique_id}")
    await _create_summary_note(company_id, f"user-{unique_id}", entity_id)
    try:
        async with _networkle_skill_service(
            monkeypatch,
            {
                "summary": "Structured summary from artifact",
                "entities": ["Yandex", "Sber"],
            },
        ) as service:
            payload = await resume_networkle_skill(service.compute_daily_summary, date_str=_SUMMARY_DATE)
        assert payload["summary"] == "Structured summary from artifact"
        assert payload["entities"] == ["Yandex", "Sber"]
    finally:
        _ = await NetworkleEntity.delete_returning(entity_id)


@pytest.mark.asyncio
async def test_compute_daily_summary_adds_inline_entity_links_from_note_graph(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    user_id = f"user-{unique_id}"
    note_id = f"note-{unique_id}"
    org_id = f"org-{unique_id}"
    _bind_summary_company(company_id, user_id)
    await _create_summary_note(
        company_id,
        user_id,
        note_id,
        description="Обсудили Yandex",
        namespace="sales",
    )
    await NetworkleEntity.create(
        NetworkleEntity(
            entity_id=org_id,
            company_id=company_id,
            user_id=user_id,
            entity_type="company",
            name="Yandex",
            namespace="sales",
        )
    )
    await Relationship.create(
        Relationship(
            relationship_id=f"rel-{unique_id}",
            company_id=company_id,
            source_entity_id=note_id,
            target_entity_id=org_id,
            relationship_type="mentions",
            namespace="sales",
        )
    )
    try:
        async with _networkle_skill_service(
            monkeypatch,
            {
                "summary": "Договорились с Yandex о следующей встрече",
                "entities": ["Yandex"],
            },
        ) as service:
            payload = await resume_networkle_skill(
                service.compute_daily_summary,
                date_str=_SUMMARY_DATE,
                namespace="sales",
            )
        assert payload["summary"] == (
            "Договорились с "
            f"[@Yandex](entity:{org_id})"
            " о следующей встрече"
        )
        assert payload["entity_links"] == [
            {
                "entity_id": org_id,
                "name": "Yandex",
                "entity_type": "company",
                "namespace": "sales",
            }
        ]
    finally:
        _ = await Relationship.delete_by_company_and_relationship_id(
            company_id,
            f"rel-{unique_id}",
        )
        _ = await NetworkleEntity.delete_returning(note_id)
        _ = await NetworkleEntity.delete_returning(org_id)


@pytest.mark.asyncio
async def test_compute_daily_summary_uses_nested_structured_output_summary(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, f"user-{unique_id}")
    await _create_summary_note(company_id, f"user-{unique_id}", entity_id)
    try:
        async with _networkle_skill_service(
            monkeypatch,
            {
                "structured_output": {
                    "summary": "Nested structured summary",
                    "entities": ["Ozon"],
                    "highlights": [],
                }
            },
        ) as service:
            payload = await resume_networkle_skill(service.compute_daily_summary, date_str=_SUMMARY_DATE)
        assert payload["summary"] == "Nested structured summary"
        assert payload["entities"] == ["Ozon"]
    finally:
        _ = await NetworkleEntity.delete_returning(entity_id)


@pytest.mark.asyncio
async def test_compute_daily_summary_uses_entities_from_notes_when_payload_entities_empty(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, f"user-{unique_id}")
    await _create_summary_note(
        company_id,
        f"user-{unique_id}",
        entity_id,
        name="Встреча с @Yandex",
        description="Обсудили планы с @Sber и @Yandex",
        tags=["Альфа Банк"],
    )
    try:
        async with _networkle_skill_service(
            monkeypatch,
            {"summary": "Итог дня без списка сущностей"},
        ) as service:
            payload = await resume_networkle_skill(service.compute_daily_summary, date_str=_SUMMARY_DATE)
        assert payload["summary"] == "Итог дня без списка сущностей"
        assert payload["entities"] == ["Альфа Банк", "Yandex", "Sber"]
    finally:
        _ = await NetworkleEntity.delete_returning(entity_id)


@pytest.mark.asyncio
async def test_compute_daily_summary_raises_when_summary_empty(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, f"user-{unique_id}")
    await _create_summary_note(company_id, f"user-{unique_id}", entity_id)
    body = {
        "summary": "",
        "entities": [],
        "key_events": ["Событие дня"],
        "highlights": ["Главное"],
        "statistics": {"entities_created": 0, "notes_added": 0, "tasks_completed": 0},
    }
    try:
        async with _networkle_skill_service(
            monkeypatch,
            {"res": json.dumps(body, ensure_ascii=False)},
        ) as service:
            with pytest.raises(ValueError, match="empty summary"):
                await resume_networkle_skill(service.compute_daily_summary, date_str=_SUMMARY_DATE)
    finally:
        _ = await NetworkleEntity.delete_returning(entity_id)


@pytest.mark.asyncio
async def test_extract_json_from_text_falls_through_invalid_fence() -> None:
    _set_test_context()
    async with _networkle_graph() as di:
        service = di.entity_service
    fenced = service._extract_json_from_text('```json\n{"summary": "ok"}\n```')
    assert fenced == {"summary": "ok"}
    fallback = service._extract_json_from_text(
        '```json\nnot-json\n```\n{"summary": "later"}'
    )
    assert fallback == {"summary": "later"}
    assert service._extract_json_from_text("no braces here") == {}


@pytest.mark.asyncio
async def test_summary_uses_current_agent_output_only(networkle_di: NetworkleDi) -> None:
    task: JsonObject = {
        "history": [
            {"role": "ROLE_AGENT", "parts": [{"data": {"summary": "previous"}}]},
            {"role": "ROLE_USER", "parts": [{"data": {"summary": "input"}}]},
        ],
        "status": {"message": {"parts": [{"data": {"summary": "current"}}]}},
    }
    service = networkle_di.entity_service
    assert service._extract_data_from_a2a_task(task) == {"summary": "current"}
    assert service._a2a_result_data_from_payload({"status": "completed", "task": task}) == {
        "summary": "current"
    }
    assert service._extract_data_from_a2a_task(
        {"history": [{"role": "ROLE_USER", "parts": [{"data": {"summary": "input"}}]}]}
    ) == {}


@pytest.mark.asyncio
async def test_extract_data_from_a2a_response_res_as_dict_not_string() -> None:
    _set_test_context()
    async with _networkle_graph() as di:
        service = di.entity_service
    out = service._extract_data_from_a2a_task(
        _a2a_task({"res": {"summary": "OK", "entities": []}})
    )
    assert out.get("summary") == "OK"


@pytest.mark.asyncio
async def test_extract_data_from_a2a_response_skips_node_complete_telemetry() -> None:
    _set_test_context()
    async with _networkle_graph() as di:
        service = di.entity_service
    out = service._extract_data_from_a2a_task(
        _a2a_task(
            {"res": {"event": "node_complete", "node_id": "main", "node_type": "llm_node"}},
            {
                "content": json.dumps(
                    {
                        "note": {
                            "entity_type": "note",
                            "name": "Встреча",
                            "description": "Итог встречи для NETWORKLE анализа",
                        },
                        "entities": [
                            {
                                "entity_type": "task",
                                "name": "Иван",
                                "description": "Контакт из встречи менеджер",
                            }
                        ],
                        "relationships": [],
                    },
                    ensure_ascii=False,
                )
            },
        )
    )
    assert out.get("note") is not None
    entities = out.get("entities")
    assert isinstance(entities, list)
    assert len(entities) == 1


@pytest.mark.asyncio
async def test_update_entity_note_date_triggers_both_dates(
    monkeypatch: pytest.MonkeyPatch,
    unique_id: str,
) -> None:
    company_id = f"sum-{unique_id}"
    user_id = f"user-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, user_id)
    await _create_summary_note(
        company_id,
        user_id,
        entity_id,
        description="old",
        namespace="sales",
        note_date=date.fromisoformat("2026-03-27"),
    )
    recorded: list[tuple[object, object]] = []

    async def record_enqueue(*_args: object, **kwargs: object) -> None:
        recorded.append((kwargs.get("date_str"), kwargs.get("namespace")))

    async def skip_index(_rag: object, _entity: object, *, replace: bool) -> None:
        _ = replace

    monkeypatch.setattr(entity_service_module, "enqueue", record_enqueue)
    monkeypatch.setattr(entity_service_module, "index_networkle_entity", skip_index)
    async with _service_with_redis_cache() as (service, cache):
        _ = await service._namespace_service.get_or_create("sales")
        _ = await service._namespace_service.get_or_create("support")
        try:
            async with _local_platform_events():
                updated = await service.update_entity(
                    entity_id=entity_id,
                    updates={
                        "note_date": date.fromisoformat("2026-03-28"),
                        "namespace": "support",
                    },
                )
            assert updated.namespace == "support"
            assert updated.note_date == date.fromisoformat("2026-03-28")
            assert recorded == [("2026-03-28", "support")]
            emptied = await cache.get_state(
                company_id=company_id,
                namespace="sales",
                date_str="2026-03-27",
            )
            assert emptied is not None
            assert emptied["summary"] == "За 2026-03-27 заметок не найдено."
        finally:
            await _clear_summary_state(cache, company_id, "sales", "2026-03-27")
            await _clear_summary_state(cache, company_id, "support", "2026-03-28")
            _ = await NetworkleEntity.delete_returning(entity_id)
            tasks = await NetworkleTask.list_namespace_unordered(
                company_id,
                "support",
                "daily_summary",
            )
            for task in tasks:
                _ = await NetworkleTask.delete_by_id(task.task_id)


@pytest.mark.asyncio
async def test_delete_entity_note_triggers_rebuild(unique_id: str) -> None:
    company_id = f"sum-{unique_id}"
    user_id = f"user-{unique_id}"
    entity_id = f"note-{unique_id}"
    _bind_summary_company(company_id, user_id)
    await _create_summary_note(
        company_id,
        user_id,
        entity_id,
        namespace="sales",
        note_date=date.fromisoformat("2026-03-28"),
    )
    async with _service_with_redis_cache() as (service, cache):
        try:
            async with _local_platform_events():
                success = await service.delete_entity(entity_id)
            assert success is True
            assert await NetworkleEntity.get(entity_id) is None
            emptied = await cache.get_state(
                company_id=company_id,
                namespace="sales",
                date_str="2026-03-28",
            )
            assert emptied is not None
            assert emptied["summary"] == "За 2026-03-28 заметок не найдено."
        finally:
            await _clear_summary_state(cache, company_id, "sales", "2026-03-28")
            _ = await NetworkleEntity.delete_returning(entity_id)


@pytest.mark.asyncio
@pytest.mark.parametrize(("kind", "reason", "key"), [
    ("input", "document_whole", "analysis_whole_limit"),
    ("input", "document_calls", "analysis_call_limit"),
    ("input", "document_catalog", "analysis_input_limit"),
    ("input", "document_record", "analysis_record_limit"),
    ("input", "document_changed", "analysis_changed"),
    ("input", "document_window", "analysis_unknown_window"),
    ("input", "document_progress", "analysis_no_progress"),
    ("output", "output_limit", "analysis_output_limit"),
    ("output", "document_output_calls", "analysis_output_calls"),
    ("output", "document_output_whole", "analysis_output_whole"),
    ("output", "document_output_record", "analysis_output_record"),
    ("output", "document_output_progress", "analysis_output_record"),
    ("", "", "analysis_unavailable"),
])
async def test_analysis_explains_safe_error_without_provider_text(
    networkle_di: NetworkleDi, kind: str, reason: str, key: str,
) -> None:
    message: JsonObject = {
        "metadata": {"llm_limit": kind, "llm_limit_reason": reason},
        "parts": [{"text": "PRIVATE DATA"}],
    }
    with pytest.raises(A2AClientError) as error:
        _ = networkle_di.entity_service._a2a_result_data_from_payload({
            "status": "failed", "error": "PRIVATE DATA", "task": {"status": {"message": message}},
        })
    translated = t(f"networkle.note_view.{key}")
    assert str(error.value) == translated and "PRIVATE DATA" not in translated
    assert translated and not translated.startswith("networkle.")
