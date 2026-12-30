"""Журнал фоновых задач NetWorkle."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, Query, execute_raw

from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object
from core.utils.time import utcnow

NETWORKLE_TASK_TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled", "rolled_back"})
_RUNNING_GUARD = "status NOT IN ('completed', 'failed', 'cancelled', 'rolled_back')"
_WORKER_TERMINAL_GUARD = "status IN ('pending', 'running')"


class NetworkleTask(PlatformModel):
    """Строка ``networkle_tasks``. Ответ API — эта же модель."""

    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "networkle_tasks"
        indexes: list[Index] = [
            Index(["company_id", "namespace", "status"]),
        ]

    task_id: str = DbField(db_pk=True, max_length=100)
    task_type: str = DbField(max_length=64)
    company_id: str = DbField(max_length=100, db_index=True)
    namespace: str = DbField(max_length=100, db_index=True)
    user_id: str = DbField(max_length=100)
    created_at: datetime = instant_field(default_factory=utcnow)
    updated_at: datetime = instant_field(default_factory=utcnow)
    status: str = DbField(default="pending", max_length=32, db_index=True)
    stage: str = DbField(default="pending", max_length=64)
    progress_pct: int = DbField(default=0)
    error_message: str | None = DbField(default=None, db_type="TEXT")
    payload: JsonObject = DbField(default_factory=dict, db_type="JSONB")
    taskiq_task_id: str | None = DbField(default=None, max_length=220)
    cancel_requested: bool = DbField(default=False)
    started_at: datetime | None = instant_field(default=None)
    completed_at: datetime | None = instant_field(default=None)

    @classmethod
    async def create(cls, task: Self) -> Self:
        return await cls.objects.create(instance=task)

    @classmethod
    def _namespace_tasks(
        cls,
        company_id: str,
        namespace: str | None,
        task_type: str | None,
    ) -> Query[Self]:
        rows = cls.objects.filter(company_id=company_id)
        if namespace is not None:
            rows = rows.filter(namespace=namespace)
        if task_type is not None:
            rows = rows.filter(task_type=task_type)
        return rows

    @classmethod
    async def list_namespace_unordered(
        cls,
        company_id: str,
        namespace: str | None,
        task_type: str | None,
    ) -> list[Self]:
        """Задачи компании без порядка. namespace и task_type None не фильтруют."""
        return await cls._namespace_tasks(company_id, namespace, task_type).all()

    @classmethod
    async def list_namespace_by_created_at_desc(
        cls,
        company_id: str,
        namespace: str | None,
        task_type: str | None,
        *,
        limit: int,
        offset: int,
    ) -> list[Self]:
        """Задачи компании, ORDER BY created_at DESC."""
        if limit < 1:
            raise ValueError("limit must be positive")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        return await (
            cls._namespace_tasks(company_id, namespace, task_type)
            .order_by("-created_at")
            .limit(limit)
            .offset(offset)
            .all()
        )

    @classmethod
    async def count_namespace(
        cls,
        company_id: str,
        namespace: str | None,
        task_type: str | None,
    ) -> int:
        """Число задач компании. namespace и task_type None не фильтруют."""
        return await cls._namespace_tasks(company_id, namespace, task_type).count()

    @classmethod
    async def by_company_and_task_id(
        cls,
        company_id: str,
        task_id: str,
    ) -> Self | None:
        return await cls.objects.filter(
            task_id=task_id,
            company_id=company_id,
        ).get_or_none()

    @classmethod
    async def advance_document(cls, task_id: str, company_id: str, user_id: str, completed_parts: int) -> bool:
        """Delayed or duplicate progress must never replace a newer stage or terminal status."""
        rows = await execute_raw(
            """
            UPDATE networkle_tasks
            SET stage = 'document_parts', updated_at = $5,
                payload = payload || jsonb_build_object('completed_parts', $4::int)
            WHERE task_id = $1 AND company_id = $2 AND user_id = $3
              AND task_type = 'note_analyze' AND status = 'running' AND NOT cancel_requested
              AND stage IN ('analyzing', 'waiting_ai', 'document_parts')
              AND COALESCE((payload ->> 'completed_parts')::int, -1) < $4::int
            RETURNING task_id
            """, [task_id, company_id, user_id, completed_parts, utcnow()], using="networkle",
        )
        return bool(rows)

    @classmethod
    async def patch_progress(
        cls,
        task_id: str,
        company_id: str,
        *,
        status: str | None = None,
        stage: str | None = None,
        progress_pct: int | None = None,
        error_message: str | None = None,
        payload_patch: JsonObject | None = None,
        cancel_requested: bool | None = None,
        taskiq_task_id: str | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        table = cls.get_table_name()
        now = utcnow()
        assignments = ["updated_at = $3"]
        params: list[str | int | datetime | bool | None] = [task_id, company_id, now]

        def bind(column: str, value: str | int | datetime | bool | None) -> None:
            params.append(value)
            assignments.append(f"{column} = ${len(params)}")

        if status is not None:
            bind("status", status)
        if stage is not None:
            bind("stage", stage)
        if progress_pct is not None:
            bind("progress_pct", progress_pct)
        if error_message is not None:
            bind("error_message", error_message)
        if cancel_requested is not None:
            bind("cancel_requested", cancel_requested)
        if taskiq_task_id is not None:
            bind("taskiq_task_id", taskiq_task_id)
        if started_at is not None:
            bind("started_at", started_at)
        if completed_at is not None:
            bind("completed_at", completed_at)
        if payload_patch is not None:
            params.append(json.dumps(payload_patch))
            assignments.append(f"payload = payload || ${len(params)}::jsonb")
        where = ["task_id = $1", "company_id = $2"]
        if status == "running":
            where.append(_RUNNING_GUARD)
        if status in ("completed", "failed", "cancelled"):
            where.append(_WORKER_TERMINAL_GUARD)
        _ = await execute_raw(
            "UPDATE "
            + table
            + " SET "
            + ", ".join(assignments)
            + " WHERE "
            + " AND ".join(where),
            params,
            using="networkle",
        )

    @classmethod
    async def cancel_if_requested(cls) -> list[NetworkleTask]:
        table = cls.get_table_name()
        now = utcnow()
        rows = await execute_raw(
            "UPDATE "
            + table
            + " SET status = 'cancelled', stage = 'cancelled', "
            + "completed_at = $1, cancel_requested = false, error_message = NULL, updated_at = $1 "
            + "WHERE status IN ('pending', 'running') AND cancel_requested "
            + "RETURNING row_to_json("
            + table
            + ") AS item",
            [now],
            using="networkle",
        )
        return [_task_from_row(row) for row in rows]

    @classmethod
    async def close_stale(cls, *, cutoff: datetime) -> list[NetworkleTask]:
        table = cls.get_table_name()
        now = utcnow()
        message = "Задача прервана: нет активности воркера (перезапуск сервиса или сбой процесса)."
        rows = await execute_raw(
            "UPDATE "
            + table
            + " SET "
            + "status = CASE WHEN cancel_requested THEN 'cancelled' ELSE 'failed' END, "
            + "stage = CASE WHEN cancel_requested THEN 'cancelled' ELSE 'failed' END, "
            + "progress_pct = CASE WHEN cancel_requested THEN progress_pct ELSE 100 END, "
            + "completed_at = $1, cancel_requested = false, "
            + "error_message = CASE WHEN cancel_requested THEN NULL ELSE $2 END, "
            + "updated_at = $1 "
            + "WHERE status IN ('pending', 'running') AND updated_at < $3 "
            + "RETURNING row_to_json("
            + table
            + ") AS item",
            [now, message, cutoff],
            using="networkle",
        )
        return [_task_from_row(row) for row in rows]

    @classmethod
    async def list_for_note_by_created_at_desc(
        cls,
        *,
        company_id: str,
        namespace: str | None,
        task_type: str | None,
        note_id: str,
        limit: int,
        offset: int,
    ) -> list[NetworkleTask]:
        """Задачи заметки, ORDER BY created_at DESC, окно limit и offset."""
        table = cls.get_table_name()
        where_sql, params = _note_filter(company_id, namespace, task_type, note_id)
        params.append(limit)
        limit_placeholder = f"${len(params)}"
        params.append(offset)
        offset_placeholder = f"${len(params)}"
        rows = await execute_raw(
            "SELECT row_to_json("
            + table
            + ") AS item FROM "
            + table
            + f" WHERE {where_sql} ORDER BY created_at DESC "
            + f"LIMIT {limit_placeholder} OFFSET {offset_placeholder}",
            params,
            using="networkle",
        )
        return [_task_from_row(row) for row in rows]

    @classmethod
    async def count_by_note_id(
        cls,
        *,
        company_id: str,
        namespace: str | None,
        task_type: str | None,
        note_id: str,
    ) -> int:
        table = cls.get_table_name()
        where_sql, params = _note_filter(company_id, namespace, task_type, note_id)
        rows = await execute_raw(
            "SELECT count(*)::int AS total FROM " + table + " WHERE " + where_sql,
            params,
            using="networkle",
        )
        return _count_cell(rows)

    @classmethod
    async def latest_active_by_payload_keys_created_at_desc(
        cls,
        task_type: str,
        data_key_values: dict[str, str],
        namespace: str,
        company_id: str,
    ) -> NetworkleTask | None:
        """Последняя активная задача этих ключей payload, ORDER BY created_at DESC. Нет строки — None."""
        table = cls.get_table_name()
        clauses = [
            "company_id = $1",
            "namespace = $2",
            "task_type = $3",
            "status IN ('pending', 'running')",
        ]
        params: list[str] = [company_id, namespace, task_type]
        for key, value in data_key_values.items():
            params.append(key)
            key_placeholder = f"${len(params)}"
            params.append(value)
            value_placeholder = f"${len(params)}"
            clauses.append(f"payload->>{key_placeholder} = {value_placeholder}")
        rows = await execute_raw(
            "SELECT row_to_json("
            + table
            + ") AS item FROM "
            + table
            + " WHERE "
            + " AND ".join(clauses)
            + " ORDER BY created_at DESC LIMIT 1",
            params,
            using="networkle",
        )
        if len(rows) == 0:
            return None
        return _task_from_row(rows[0])

    @classmethod
    async def count_knowledge_import_in_progress(
        cls,
        namespace: str,
        *,
        company_id: str,
    ) -> int:
        return await cls.objects.filter(
            company_id=company_id,
            namespace=namespace,
            task_type="knowledge_import",
            status__in=["pending", "running"],
        ).count()

    @classmethod
    async def count_knowledge_import_awaiting_review(
        cls,
        namespace: str,
        *,
        company_id: str,
    ) -> int:
        table = cls.get_table_name()
        rows = await execute_raw(
            "SELECT count(*)::int AS total FROM "
            + table
            + " WHERE company_id = $1 AND namespace = $2 AND task_type = 'knowledge_import' "
            + "AND status IN ('completed', 'failed', 'cancelled') "
            + "AND payload->>'review_completed_at' IS NULL",
            [company_id, namespace],
            using="networkle",
        )
        return _count_cell(rows)


def _note_filter(
    company_id: str,
    namespace: str | None,
    task_type: str | None,
    note_id: str,
) -> tuple[str, list[str | int]]:
    clauses = ["company_id = $1"]
    params: list[str | int] = [company_id]
    if namespace is not None:
        params.append(namespace)
        clauses.append(f"namespace = ${len(params)}")
    if task_type is not None:
        params.append(task_type)
        clauses.append(f"task_type = ${len(params)}")
    params.append(note_id)
    clauses.append(f"payload->>'note_id' = ${len(params)}")
    return " AND ".join(clauses), params


def _count_cell(rows: Sequence[JsonValue]) -> int:
    if len(rows) != 1:
        raise ValueError("networkle task count returned empty value")
    total = require_json_object(rows[0], "networkle_task_count")["total"]
    if isinstance(total, bool) or not isinstance(total, int):
        raise TypeError("networkle task count must be int")
    return total


def _task_from_row(row: JsonValue) -> NetworkleTask:
    parsed = require_json_object(row, "networkle_task")
    raw_item = parsed["item"]
    if isinstance(raw_item, str):
        payload = parse_json_object(raw_item, "networkle_task")
    else:
        payload = require_json_object(raw_item, "networkle_task")
    raw_body = payload.get("payload")
    if isinstance(raw_body, str):
        payload["payload"] = parse_json_object(raw_body, "networkle_task.payload")
    return NetworkleTask.model_validate(payload)
