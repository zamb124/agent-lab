"""
Подготовка NETWORKLE для E2E: namespace g_{unique_id} и типы contact/organization/project.

Вызывается из фикстуры networkle_client, без getfixturevalue внутри async autouse.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from typing import AbstractSet, Any

import pytest
from httpx2 import AsyncClient

from apps.networkle.constants_graph import CALL_ENTITY_TYPE_ID, MEETING_ENTITY_TYPE_ID
from apps.networkle.di import NetworkleDi
from apps.networkle.models.entity_type import EntityType
from apps.networkle.services.namespace_template_service import NamespaceTemplateService
from apps.networkle.tasks.task_names import NETWORKLE_GENERATE_NAMESPACE_SUGGESTS
from core.scheduler.models import (
    PlatformScheduleCreateRequest,
    PlatformScheduledTask,
    PlatformScheduleType,
)
from core.tasks import enqueue
from core.types import JsonObject, require_json_object
from tests.fixtures.auth import CompanySessions, Principal

SuggestTick = Callable[[str], Awaitable[JsonObject]]


@asynccontextmanager
async def suggestion_schedule(
    client: AsyncClient, headers: dict[str, str], namespace: str,
) -> AsyncIterator[PlatformScheduledTask]:
    schedules = "/scheduler/api/v1/schedules"
    request = PlatformScheduleCreateRequest(
        target_service="networkle", task_name=NETWORKLE_GENERATE_NAMESPACE_SUGGESTS.name,
        queue_name="networkle", schedule_type=PlatformScheduleType.INTERVAL,
        interval_seconds=86400, payload={"namespace": namespace},
    )
    response = await client.post(schedules, headers=headers, json=request.model_dump(mode="json"))
    response.raise_for_status()
    schedule = PlatformScheduledTask.model_validate_json(response.content)
    try:
        yield schedule
    finally:
        cancelled = await client.post(f"{schedules}/{schedule.schedule_task_id}/cancel", headers=headers)
        cancelled.raise_for_status()


@pytest.fixture
async def suggest_tick(
    scheduler_client_http: AsyncClient, auth_headers_system: dict[str, str], networkle_worker: None,
) -> AsyncIterator[SuggestTick]:
    """Одна запись Scheduler на сценарий. Каждый вызов доставляет её через TaskIQ."""
    _ = networkle_worker
    schedule: PlatformScheduledTask | None = None
    async with AsyncExitStack() as cleanup:
        async def tick(namespace: str) -> JsonObject:
            nonlocal schedule
            if schedule is None:
                schedule = await cleanup.enter_async_context(
                    suggestion_schedule(scheduler_client_http, auth_headers_system, namespace),
                )
            assert schedule.payload["namespace"] == namespace
            task = await enqueue(
                NETWORKLE_GENERATE_NAMESPACE_SUGGESTS, background_kind="networkle_suggest",
                company_id=schedule.company_id, namespace=namespace, schedule_task_id=schedule.schedule_task_id,
            )
            result = await task.wait_result(timeout=90)
            assert not result.is_err, f"Task failed: {result.error}"
            return require_json_object(result.return_value, "suggest summary")

        yield tick


async def networkle_workspace(actor: Principal, di: NetworkleDi) -> Principal:
    """Initialize the same tenant and storage prefix that its clients will use."""
    async with actor.context():
        _ = await di.company_init_service.initialize_company(actor.company_id)
    return actor


_PER_TEST_CLONED_TYPE_IDS = (
    MEETING_ENTITY_TYPE_ID,
    CALL_ENTITY_TYPE_ID,
    "organization",
    "project",
)


async def ensure_entity_type_in_namespace(
    networkle_client: AsyncClient,
    headers: dict[str, Any],
    type_id: str,
    type_name: str,
    namespace_id: str,
    *,
    max_retries: int = 5,
) -> None:
    for attempt in range(max_retries):
        response = await networkle_client.get(
            f"/networkle/api/v1/entity-types/{type_id}",
            params={"namespace": namespace_id},
            headers=headers,
        )
        if response.status_code == 200:
            return
        if response.status_code != 404:
            raise AssertionError(
                f"Не удалось проверить entity type '{type_id}' в {namespace_id!r}: "
                f"{response.status_code} {response.text}"
            )
        create_response = None
        def_response = await networkle_client.get(
            f"/networkle/api/v1/entity-types/{type_id}",
            params={"namespace": "default"},
            headers=headers,
        )
        if def_response.status_code == 200:
            src = def_response.json()
            create_body: dict[str, Any] = {
                "type_id": type_id,
                "namespace": namespace_id,
                "name": str(src.get("name") or type_name),
                "description": src.get("description"),
                "prompt": src.get("prompt"),
                "parent_type_id": src.get("parent_type_id"),
                "required_fields": src.get("required_fields") if isinstance(src.get("required_fields"), dict) else {},
                "optional_fields": src.get("optional_fields") if isinstance(src.get("optional_fields"), dict) else {},
                "icon": src.get("icon"),
                "color": src.get("color"),
                "is_event": bool(src.get("is_event", False)),
                "check_duplicates": bool(src.get("check_duplicates", True)),
                "is_context_anchor": bool(src.get("is_context_anchor", False)),
                "is_voice_target": bool(src.get("is_voice_target", False)),
                "auto_resolve_suggests": bool(src.get("auto_resolve_suggests", False)),
            }
            create_response = await networkle_client.post(
                "/networkle/api/v1/entity-types",
                json=create_body,
                headers=headers,
            )
            if create_response.status_code == 200:
                return
        else:
            create_response = await networkle_client.post(
                "/networkle/api/v1/entity-types",
                json={
                    "type_id": type_id,
                    "namespace": namespace_id,
                    "name": type_name,
                },
                headers=headers,
            )
            if create_response.status_code == 200:
                return
        if create_response.status_code == 409:
            await asyncio.sleep(0.05 * (attempt + 1))
            continue
        raise AssertionError(
            f"Не удалось создать entity type '{type_id}' в {namespace_id!r}: "
            f"{create_response.status_code} {create_response.text}"
        )
    raise AssertionError(
        f"Не удалось обеспечить entity type '{type_id}' в namespace '{namespace_id}' "
        f"после {max_retries} попыток"
    )


async def _ensure_namespace(
    networkle_client: AsyncClient,
    headers: dict[str, Any],
    namespace_id: str,
) -> None:
    response = await networkle_client.post(
        "/networkle/api/v1/namespaces",
        json={
            "name": namespace_id,
            "description": f"Test namespace {namespace_id}",
            "template_id": "sales",
        },
        headers=headers,
    )
    if response.status_code in (201, 409):
        return
    raise AssertionError(
        f"Не удалось создать namespace '{namespace_id}': "
        f"{response.status_code} {response.text}"
    )


async def ensure_networkle_namespace(
    networkle_client: AsyncClient,
    headers: dict[str, Any],
    namespace_id: str,
) -> None:
    """Создать namespace для теста (201/409 — ок)."""
    await _ensure_namespace(networkle_client, headers, namespace_id)


async def provision_networkle_test_namespace(
    template_service: NamespaceTemplateService,
    sessions: CompanySessions,
    unique_id: str,
) -> None:
    """Пространство g_{unique_id} из шаблона sales в system и company2.

    Типы шаблона и platform member/company/namespace пишет
    create_namespace_from_template. meeting, call, organization и project
    должны быть в пространстве: шаблон sales уже содержит organization и
    project, из default копируются только отсутствующие. Служебная сущность
    namespace есть в NETWORKLE и OpenFGA; в векторный индекс фикстура её не кладёт.
    """
    namespace_id = f"g_{unique_id}"
    type_ids: list[str] = list(_PER_TEST_CLONED_TYPE_IDS)

    async def create(actor: Principal) -> None:
        company_id = actor.company_id
        async with actor.context():
            _ = await template_service.create_namespace_from_template(
                namespace_name=namespace_id,
                namespace_description=f"Test namespace {namespace_id}",
                template_id="sales",
                index_namespace_entity=False,
            )
            sources = await EntityType.list_by_type_ids_unordered(
                company_id,
                namespace="default",
                type_ids=type_ids,
            )
            found = {row.type_id for row in sources}
            missing = [type_id for type_id in _PER_TEST_CLONED_TYPE_IDS if type_id not in found]
            if missing:
                raise ValueError(
                    f"default namespace of {company_id} is missing entity types: {', '.join(missing)}"
                )
            present = {
                row.type_id
                for row in await EntityType.list_by_type_ids_unordered(
                    company_id,
                    namespace=namespace_id,
                    type_ids=type_ids,
                )
            }
            pending = [source for source in sources if source.type_id not in present]
            if len(pending) > 0:
                await EntityType.create_many(
                    [
                        EntityType.copy_into_namespace(source, namespace_id)
                        for source in pending
                    ]
                )

    await sessions.prepare_companies(create)


async def wait_for_networkle_semantic_search_hit(
    networkle_client: AsyncClient,
    headers: dict[str, Any],
    *,
    query: str,
    entity_type: str,
    namespace: str = "default",
    max_attempts: int = 60,
    delay_sec: float = 0.15,
    required_entity_ids: AbstractSet[str] | None = None,
) -> None:
    """Ждём, пока только что созданная сущность попадёт в pgvector (дедуп в analyze).

    Для пары дубликатов передавайте ``required_entity_ids``: семантический хит по запросу
    может вернуть одну сущность раньше второй; ``SuggestService`` ищет кандидатов через
    ``search_with_similarity`` и без второй записи в индекте не создаёт suggest.
    """
    required: frozenset[str] | None = (
        frozenset(required_entity_ids) if required_entity_ids else None
    )
    for attempt in range(max_attempts):
        response = await networkle_client.post(
            "/networkle/api/v1/entities/query",
            json={
                "query": query,
                # Дедуп в analyze использует только semantic (search_with_similarity), без FTS.
                # Hybrid мог вернуть хит по тексту до готовности embedding — analyze тогда даёт create.
                "search_mode": "semantic",
                "entity_type": entity_type,
                "namespace": namespace,
                "limit": 5,
            },
            headers=headers,
        )
        if response.status_code != 200:
            raise AssertionError(
                f"search: {response.status_code} {response.text} (attempt {attempt})"
            )
        payload = response.json()
        items = payload.get("items", []) if isinstance(payload, dict) else []
        if len(items) == 0:
            await asyncio.sleep(delay_sec)
            continue
        if required is not None:
            found = {
                str(item["entity_id"])
                for item in items
                if isinstance(item, dict) and item.get("entity_id") is not None
            }
            if not required.issubset(found):
                await asyncio.sleep(delay_sec)
                continue
        return
    raise AssertionError(
        f"семантический поиск не увидел {entity_type!r} query={query!r} "
        f"за {max_attempts * delay_sec:.1f}s"
        + (
            f"; required_entity_ids={sorted(required)!r}"
            if required is not None
            else ""
        )
    )


async def wait_daily_summary_rebuild_done(
    networkle_client: AsyncClient,
    headers: dict[str, Any],
    *,
    date_str: str,
    namespace: str | None = None,
    max_attempts: int = 100,
    delay_sec: float = 0.1,
) -> dict[str, Any]:
    """Ждём снятия revalidating, чтобы NETWORKLE worker не забирал mock LLM следующего теста."""
    body: dict[str, Any] = {"date": date_str}
    if namespace is not None:
        body["namespace"] = namespace
    last: dict[str, Any] = {}
    for _ in range(max_attempts):
        response = await networkle_client.post(
            "/networkle/api/v1/entities/daily-summary",
            json=body,
            headers=headers,
        )
        if response.status_code != 200:
            raise AssertionError(f"daily-summary: {response.status_code} {response.text}")
        last = response.json()
        if last.get("revalidating") is not True:
            return last
        await asyncio.sleep(delay_sec)
    raise AssertionError(
        f"daily-summary: revalidating не снят для {date_str!r}: {last!r}"
    )
