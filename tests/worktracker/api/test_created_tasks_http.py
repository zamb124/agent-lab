"""Список своих задач через сетевой HTTP, включая изменения между чтениями."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from httpx2 import AsyncClient
from oxyde import execute_raw

from core.authz import AuthzService
from core.identity.company_membership import remove_company_membership
from core.models.identity_models import Company, User
from core.types import parse_json_object, require_json_array, require_json_object
from core.worktracker.models import UserActor, WorkItem
from scripts.testing.load_metrics import elapsed, timings
from tests.worktracker.conftest import API_PREFIX
from tests.worktracker.helpers.applicant import applicant_headers, create_applicant
from tests.worktracker.helpers.author_index import author_index_definition

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(120)]
WORK_ITEMS = f"{API_PREFIX}/work-items"


@pytest.mark.parametrize("by_key", [False, True], ids=["list", "card"])
async def test_page_and_count_share_snapshot(
    worktracker_client_http: AsyncClient, auth_headers_system: dict[str, str],
    system_user_id: str, unique_id: str, by_key: bool,
) -> None:
    """Одна и та же задача появляется и исчезает во время чтения. Возможны ровно два ответа."""
    stamp = datetime.now(UTC)
    namespace = f"snapshot_{unique_id}"
    item = WorkItem(
        work_item_id=f"wi_snapshot_{unique_id}", company_id="system", namespace=namespace, title="Оплата",
        created_by=UserActor(user_id=system_user_id), created_at=stamp, updated_at=stamp,
    )
    params: dict[str, bool | int | str] = {"created_by_me": True, "limit": 1}
    if by_key:
        params["work_item_id"] = item.work_item_id
    else:
        params["namespace"] = namespace

    async def read() -> int:
        response = await worktracker_client_http.get(WORK_ITEMS, params=params, headers=auth_headers_system)
        assert response.status_code == 200, response.text
        page = parse_json_object(response.content)
        ids = [require_json_object(row)["work_item_id"] for row in require_json_array(page["items"])]
        assert ids in ([], [item.work_item_id])
        assert page["total"] == len(ids), (page["total"], ids)
        return len(ids)

    async def watch() -> None:
        for _ in range(12):
            _ = await read()

    assert await read() == 0
    try:
        _ = await WorkItem.create(item)
        assert await read() == 1
        beyond = await worktracker_client_http.get(
            WORK_ITEMS, params={**params, "offset": 1}, headers=auth_headers_system,
        )
        assert beyond.status_code == 200, beyond.text
        assert parse_json_object(beyond.content) == {"items": [], "total": 1, "limit": 1, "offset": 1}
        async with asyncio.TaskGroup() as group:
            readers = [group.create_task(watch()) for _ in range(4)]
            while not all(reader.done() for reader in readers):
                assert await WorkItem.delete_in_company("system", item.work_item_id)
                _ = await WorkItem.create(item)
    finally:
        _ = await WorkItem.delete_in_company("system", item.work_item_id)
    assert await read() == 0


@dataclass(frozen=True)
class Reader:
    user_id: str
    headers: dict[str, str]
    keys: list[str]


async def release_reader(authz: AuthzService, user: User) -> None:
    company = await Company.get("system")
    assert company and user.user_id in company.members
    await remove_company_membership(authz=authz, user=user, company=company, allow_empty_companies=True)
    assert await User.delete_by_id(user.user_id)


@pytest_asyncio.fixture
async def readers(
    authz_service: AuthzService, unique_id: str, auth_headers_system: dict[str, str], pytestconfig: pytest.Config,
) -> AsyncIterator[list[Reader]]:
    """Восемь настоящих членов компании. Остальные авторы нужны только для распределения данных."""
    _ = auth_headers_system
    full = pytestconfig.getoption("--worktracker-http-load")
    count = 100 if full else 12
    scope = f"load_{unique_id}"
    accounts: list[Reader] = []
    async with AsyncExitStack() as stack:
        for index in range(8):
            user = await create_applicant(authz_service, f"{scope}_{index}", "system")
            _ = stack.push_async_callback(release_reader, authz_service, user)
            keys = [f"{scope}_{index}_{number:03}" for number in range(count, 0, -1)]
            accounts.append(Reader(user.user_id, applicant_headers(user, "system"), keys))
        authors = [reader.user_id for reader in accounts]
        if full:
            authors.extend(f"background_{scope}_{index}" for index in range(992))
        # По четыре одинаковые даты подряд. Граница второй страницы разрезает группу.
        _ = await execute_raw(
            """
            INSERT INTO work_items
                (work_item_id, company_id, namespace, title, created_by, created_at, updated_at,
                 labels, assignment, hooks, links, variables, attachments)
            SELECT $1 || '_' || (pos - 1) || '_' || lpad(n::text, 3, '0'), 'system', $1,
                   'Оплата ' || author, jsonb_build_object('actor_kind','user','user_id',author),
                   timestamp '2026-12-15' + ((n-1)/4) * interval '1 second', timestamp '2026-12-16',
                   '[]', '{"assignee_kind":"unassigned"}', '[]', '[]', '{}', '[]'
            FROM jsonb_array_elements_text($2::jsonb) WITH ORDINALITY AS authors(author,pos)
            CROSS JOIN generate_series(1, $3::int) AS seq(n)
            """,
            [scope, json.dumps(authors), count], using="worktracker",
        )
        try:
            if full:
                # Предыдущая проверка прогревает план карточки на почти пустой таблице.
                # Для замера на 100 000 задачах обновляем статистику до первого запроса.
                _ = await execute_raw("ANALYZE work_items", [], using="worktracker")
            assert await WorkItem.count_for_filters("system", namespace=scope) == count * len(authors)
            yield accounts
        finally:
            removed = await WorkItem.objects.filter(company_id="system", namespace=scope).delete()
            assert removed == count * len(authors)


async def fetch(
    client: AsyncClient, reader: Reader, expected: list[str], total: int,
    *, cursor: str | None = None, selected: str | None = None,
) -> float:
    limit = 1 if selected else 5
    params: dict[str, bool | int | str] = {"created_by_me": True, "limit": limit}
    if cursor:
        params["before_work_item_id"] = cursor
    if selected:
        params["work_item_id"] = selected
    start = time.monotonic()
    response = await client.get(WORK_ITEMS, params=params, headers=reader.headers)
    duration = elapsed(start)
    assert response.status_code == 200, response.text
    page = parse_json_object(response.content)
    assert (page["total"], page["limit"], page["offset"]) == (total, limit, 0)
    items = [require_json_object(row) for row in require_json_array(page["items"])]
    assert [item["work_item_id"] for item in items] == expected
    for item in items:
        assert item["company_id"] == "system" and item["title"] == f"Оплата {reader.user_id}"
        assert item["created_by"] == {"actor_kind": "user", "user_id": reader.user_id}
    return duration


async def browse(client: AsyncClient, reader: Reader, cycles: int) -> list[tuple[float, float, float]]:
    keys = reader.keys
    measurements: list[tuple[float, float, float]] = []
    for _ in range(cycles):
        first = await fetch(client, reader, keys[:5], len(keys))
        second = await fetch(client, reader, keys[5:10], len(keys) - 5, cursor=keys[4])
        selected = await fetch(client, reader, [keys[7]], 1, selected=keys[7])
        measurements.append((first, second, selected))
    return measurements


@pytest.mark.timeout(900)
async def test_concurrent_personal_catalog(
    worktracker_client_http: AsyncClient, readers: list[Reader], pytestconfig: pytest.Config, tmp_path: Path,
) -> None:
    client = worktracker_client_http
    definition = await author_index_definition()
    for index, reader in enumerate(readers):
        foreign = readers[index - 1].keys[4]
        _ = await fetch(client, reader, [], 0, cursor=foreign)
        _ = await fetch(client, reader, [], 0, selected=foreign)
    full = pytestconfig.getoption("--worktracker-http-load")
    cycles = 20 if full else 1
    orders = [(1, 4, 8), (4, 8, 1), (8, 1, 4)] if full else [(8,)]
    series: list[str] = []
    async with asyncio.TaskGroup() as warmup:
        for reader in readers:
            _ = warmup.create_task(browse(client, reader, 2 if full else 1))
    for trial, order in enumerate(orders):
        for concurrency in order:
            started_at = datetime.now(UTC).isoformat()
            start = time.monotonic()
            async with asyncio.TaskGroup() as group:
                runs = [group.create_task(browse(client, readers[(trial + i) % len(readers)], cycles))
                        for i in range(concurrency)]
            wall_ms = elapsed(start)
            samples = [sample for run in runs for sample in run.result()]
            assert len(samples) == concurrency * cycles
            labels = ("first", "next", "selected")
            record = {
                "author_index": definition, "analyzed_after_load": full, "started_at": started_at,
                "trial": trial + 1, "users": concurrency, "cycles_per_user": cycles, "wall_ms": wall_ms,
                "requests": len(samples) * 3, "requests_per_second": round(3000 * len(samples) / wall_ms, 2),
                "ms": {key: timings([row[idx] for row in samples]) for idx, key in enumerate(labels)},
                "samples_ms": samples,
            }
            series.append(json.dumps(record))
    assert await author_index_definition() == definition, "Индекс автора изменился во время замера"
    _ = (tmp_path / "author-http.jsonl").write_text("\n".join(series) + "\n", encoding="utf-8")
