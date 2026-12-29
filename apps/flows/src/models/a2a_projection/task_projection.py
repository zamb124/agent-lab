"""Таблица проекции A2A."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import ClassVar
from uuid import uuid4

from a2a.types import Message, Task, TaskArtifactUpdateEvent, TaskState, TaskStatusUpdateEvent
from a2a.types.a2a_pb2 import ROLE_USER
from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw
from oxyde.exceptions import IntegrityError

from apps.flows.src.models.a2a_projection.artifact_projection import A2AArtifactProjection
from apps.flows.src.models.a2a_projection.contracts import (
    A2A_TASK_SNAPSHOT_KIND,
    ARTIFACT_UPDATE_KIND,
    STATUS_UPDATE_KIND,
    A2AEventAppendResult,
    A2AStoredEvent,
    A2ATaskProjectionMismatchError,
    A2ATaskRepositoryError,
    fingerprint_proto,
    read_projection_rows,
    task_state_name,
)
from apps.flows.src.models.a2a_projection.task_event import A2ATaskEvent, event_from_row
from apps.flows.src.models.a2a_projection.task_message import A2ATaskMessage
from apps.flows.src.state.cancellation import FlowCancelled
from core.a2a import (
    TaskProjectionAccumulator,
    artifact_payload_hash,
    artifact_to_json_dict,
    artifact_update_to_json_dict,
    is_terminal_a2a_task_state,
    mapping_from_struct,
    message_from_json_dict,
    message_to_json_dict,
    status_update_to_json_dict,
    struct_from_mapping,
    task_from_json_dict,
    task_to_json_dict,
)
from core.a2a.task_projection import TaskProjectionEvent
from core.models.platform_model import PlatformModel, instant_field
from core.pagination import OffsetPage
from core.types import JsonObject, parse_json_object, require_json_object
from core.utils.time import utcnow


class A2ATaskProjection(PlatformModel):
    """Снимок Task для чтения. Таблица ``a2a_task_projections``."""

    __database_alias__: ClassVar[str | None] = "flows"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "a2a_task_projections"
        unique_together: list[tuple[str, str]] = [("company_id", "task_id")]
        indexes: list[Index] = [
            Index(["company_id", "context_id", "updated_at"]),
            Index(["company_id", "flow_id", "updated_at"]),
            Index(["company_id", "session_id"]),
            Index(["company_id", "owner_user_id", "updated_at"]),
            Index(["company_id", "task_state"]),
            Index(["company_id", "flow_id", "status_timestamp"]),
        ]

    task_id: str = DbField(db_pk=True)
    company_id: str = DbField()
    context_id: str = DbField()
    session_id: str = DbField()
    flow_id: str = DbField()
    owner_user_id: str = DbField()
    task_state: str = DbField()
    status_timestamp: datetime | None = instant_field(default=None)
    task_json: JsonObject = DbField(db_type="JSONB")
    created_at: datetime = instant_field()
    updated_at: datetime = instant_field()
    execution_branch_id: str | None = DbField(default=None)
    task_metadata: JsonObject = DbField(default_factory=dict, db_type="JSONB")
    input_message_id: str | None = DbField(default=None)
    flow_config_version: str | None = DbField(default=None)
    latest_sequence: int = DbField(default=0, ge=0)
    is_terminal: bool = DbField(default=False)
    completed_at: datetime | None = instant_field(default=None)

    def validate_existing_scope(
        self,
        *,
        company_id: str,
        session_id: str,
        flow_id: str,
        context_id: str,
        owner_user_id: str,
    ) -> None:
        if (
            self.company_id != company_id
            or self.session_id != session_id
            or self.flow_id != flow_id
            or self.context_id != context_id
            or self.owner_user_id != owner_user_id
        ):
            raise A2ATaskRepositoryError(
                f"A2A Task {self.task_id!r} identity belongs to another scope"
            )

    @classmethod
    async def ensure_task(
        cls,
        *,
        company_id: str,
        session_id: str,
        flow_id: str,
        owner_user_id: str,
        task: Task,
        execution_branch_id: str | None = None,
        flow_config_version: str | None = None,
        input_message_id: str | None = None,
    ) -> bool:
        """Create the submitted Task snapshot exactly once."""
        if company_id.strip() == "":
            raise A2ATaskRepositoryError("company_id is required")
        if session_id.strip() == "":
            raise A2ATaskRepositoryError("session_id is required")
        if flow_id.strip() == "":
            raise A2ATaskRepositoryError("flow_id is required")
        if owner_user_id.strip() == "":
            raise A2ATaskRepositoryError("owner_user_id is required")
        if task.id.strip() == "":
            raise A2ATaskRepositoryError("task.id is required")
        if task.context_id.strip() == "":
            raise A2ATaskRepositoryError("task.context_id is required")

        # Время фиксируется при первой записи. Оно не входит в отпечаток повтора.
        now = utcnow()
        snapshot_task = Task()
        snapshot_task.CopyFrom(task)
        if not snapshot_task.status.HasField("timestamp"):
            snapshot_task.status.timestamp.FromDatetime(now)
        task_json = task_to_json_dict(snapshot_task)
        task_metadata = mapping_from_struct(task.metadata) if task.HasField("metadata") else {}
        terminal = is_terminal_a2a_task_state(task.status.state)
        projection = cls(
            task_id=task.id,
            company_id=company_id,
            context_id=task.context_id,
            session_id=session_id,
            flow_id=flow_id,
            owner_user_id=owner_user_id,
            execution_branch_id=execution_branch_id,
            task_state=task_state_name(task),
            status_timestamp=snapshot_task.status.timestamp.ToDatetime(tzinfo=UTC),
            task_json={key: value for key, value in task_json.items() if key != "artifacts"},
            task_metadata=task_metadata,
            input_message_id=input_message_id,
            flow_config_version=flow_config_version,
            latest_sequence=0,
            is_terminal=terminal,
            completed_at=now if terminal else None,
            created_at=now,
            updated_at=now,
        )
        try:
            async with atomic(using="flows"):
                _ = await cls.objects.create(instance=projection)
                for ordinal, message in enumerate(task.history):
                    if message.message_id.strip() == "":
                        raise A2ATaskRepositoryError(
                            "Task history Message.message_id is required"
                        )
                    _ = await A2ATaskMessage.objects.create(
                        instance=A2ATaskMessage(
                            task_message_id=f"{task.id}:{message.message_id}",
                            company_id=company_id,
                            task_id=task.id,
                            message_id=message.message_id,
                            ordinal=ordinal,
                            message_json=message_to_json_dict(message),
                            created_at=now,
                        )
                    )
                for ordinal, artifact in enumerate(task.artifacts):
                    if artifact.artifact_id.strip() == "":
                        raise A2ATaskRepositoryError(
                            "Task Artifact.artifact_id is required"
                        )
                    _ = await A2AArtifactProjection.objects.create(
                        instance=A2AArtifactProjection(
                            artifact_projection_id=f"{task.id}:{artifact.artifact_id}",
                            company_id=company_id,
                            task_id=task.id,
                            artifact_id=artifact.artifact_id,
                            ordinal=ordinal,
                            artifact_json=artifact_to_json_dict(artifact),
                            revision=1,
                            is_closed=True,
                            latest_sequence=0,
                            payload_hash=artifact_payload_hash(artifact),
                            created_at=now,
                            updated_at=now,
                        )
                    )
                _ = await A2ATaskEvent.objects.create(
                    instance=A2ATaskEvent(
                        task_event_id=str(uuid4()),
                        company_id=company_id,
                        task_id=task.id,
                        event_identity=f"task:{task.id}:created",
                        sequence=0,
                        event_kind=A2A_TASK_SNAPSHOT_KIND,
                        event_json=task_json,
                        source_fingerprint=fingerprint_proto(task),
                        published_at=now,
                        created_at=now,
                    )
                )
        except IntegrityError:
            async with atomic(using="flows"):
                existing = await cls.objects.filter(task_id=task.id).for_update().first()
                if existing is None:
                    raise
                existing.validate_existing_scope(
                    company_id=company_id,
                    session_id=session_id,
                    flow_id=flow_id,
                    context_id=task.context_id,
                    owner_user_id=owner_user_id,
                )
                snapshot = await A2ATaskEvent.objects.filter(
                    task_id=task.id,
                    sequence=0,
                    event_kind=A2A_TASK_SNAPSHOT_KIND,
                ).first()
                if snapshot is None or snapshot.source_fingerprint != fingerprint_proto(task):
                    raise A2ATaskRepositoryError(
                        f"A2A Task identity collision: {task.id!r}"
                    ) from None
            return False
        return True

    @classmethod
    async def append_history_message(
        cls,
        *,
        company_id: str,
        task_id: str,
        message: Message,
    ) -> None:
        """Дописывает одно сообщение в history Task и a2a_task_messages. Повтор message_id — no-op.

        ``ROLE_USER`` запрещён fail-closed: user-сообщения входят в публичную историю
        Task только через ingress канала (`append_ingress_user_message`), verbatim и
        до постановки задачи. Runtime-копии и synthesized user-реплики сюда не проходят.
        """
        if message.role == ROLE_USER:
            raise A2ATaskRepositoryError(
                "user messages enter Task history only through channel ingress"
            )
        _ = await cls._append_message_row(
            company_id=company_id,
            task_id=task_id,
            message=message,
        )

    @classmethod
    async def append_ingress_user_message(
        cls,
        *,
        company_id: str,
        task_id: str,
        message: Message,
    ) -> Task:
        """Ingress-запись user-сообщения хода: единственный канонический путь ROLE_USER в историю.

        Повтор по message_id возвращает существующую историю.
        """
        if message.role != ROLE_USER:
            raise A2ATaskRepositoryError("ingress message must be ROLE_USER")
        return await cls._append_message_row(
            company_id=company_id,
            task_id=task_id,
            message=message,
        )

    @classmethod
    async def _append_message_row(
        cls,
        *,
        company_id: str,
        task_id: str,
        message: Message,
    ) -> Task:
        if message.message_id.strip() == "":
            raise A2ATaskRepositoryError("Task history Message.message_id is required")
        async with atomic(using="flows"):
            rows = await read_projection_rows(
                cls,
                """SELECT row_to_json(t)::text AS document FROM a2a_task_projections t
                   WHERE task_id = $1 FOR UPDATE""",
                [task_id],
            )
            task_row = rows[0] if rows else None
            if task_row is None:
                raise A2ATaskRepositoryError(
                    f"A2A Task {task_id!r} must be ensured before history append"
                )
            if task_row.company_id != company_id:
                raise A2ATaskRepositoryError("A2A Task belongs to another company")
            current_task = task_from_json_dict(task_row.task_json)
            if any(existing.message_id == message.message_id for existing in current_task.history):
                return (await task_row.snapshot())[0]
            current_task.history.append(message)
            task_row.task_json = task_to_json_dict(current_task)
            task_row.updated_at = utcnow()
            _ = await task_row.save()
            _ = await A2ATaskMessage.objects.create(
                instance=A2ATaskMessage(
                    task_message_id=f"{task_id}:{message.message_id}",
                    company_id=company_id,
                    task_id=task_id,
                    message_id=message.message_id,
                    ordinal=len(current_task.history) - 1,
                    message_json=message_to_json_dict(message),
                    created_at=task_row.updated_at,
                )
            )
            return (await task_row.snapshot())[0]

    @classmethod
    async def append_event(
        cls,
        *,
        company_id: str,
        event: TaskProjectionEvent,
        event_identity: str,
        expected_sequence: int | None = None,
    ) -> A2AEventAppendResult:
        """Append event and update Task/Artifact projection in one transaction."""
        if event_identity.strip() == "":
            raise A2ATaskRepositoryError("event_identity is required")
        source_fingerprint = fingerprint_proto(event)
        async with atomic(using="flows"):
            # Keep large histories off the hot path, including PostgreSQL TOAST reads.
            locked = await cls.objects.filter(task_id=event.task_id).for_update().values(
                "company_id", "context_id", "latest_sequence", "task_state",
            ).first()
            if locked is None:
                raise A2ATaskRepositoryError(
                    f"A2A Task {event.task_id!r} must be ensured before event append"
                )
            head = require_json_object(locked, "A2A task cursor")
            if head["company_id"] != company_id:
                raise A2ATaskRepositoryError("A2A Task belongs to another company")
            if head["context_id"] != event.context_id:
                raise A2ATaskRepositoryError("A2A event context_id does not match Task")
            cursor = head["latest_sequence"]
            if type(cursor) is not int:
                raise A2ATaskProjectionMismatchError("Invalid A2A task cursor")

            duplicate = await A2ATaskEvent.find_by_event_identity(event.task_id, event_identity)
            if duplicate is not None:
                if duplicate.source_fingerprint != source_fingerprint:
                    raise A2ATaskRepositoryError(
                        f"A2A event identity collision: {event_identity!r}"
                    )
                return A2AEventAppendResult(
                    event=event_from_row(duplicate),
                    sequence=duplicate.sequence,
                    event_identity=event_identity,
                    was_created=False,
                )

            if expected_sequence is not None and cursor != expected_sequence:
                raise A2ATaskRepositoryError("A2A event based on an outdated task snapshot")
            if head["task_state"] == TaskState.Name(TaskState.TASK_STATE_CANCELED):
                raise FlowCancelled(event.task_id)
            sequence = cursor + 1
            stored_event = _enrich_event(
                event,
                event_identity=event_identity,
                sequence=sequence,
            )
            if isinstance(stored_event, TaskStatusUpdateEvent):
                if not stored_event.HasField("status"):
                    raise A2ATaskRepositoryError("A2A status update must contain status")
                if not stored_event.status.HasField("timestamp"):
                    stored_event.status.timestamp.FromDatetime(utcnow())
            event_json = _event_to_json(stored_event)
            if isinstance(stored_event, TaskStatusUpdateEvent):
                status = stored_event.status
                _ = await execute_raw(
                    """
                    UPDATE a2a_task_projections
                       SET task_json = jsonb_set(task_json, '{status}', $1::text::jsonb),
                           status_timestamp = $2::text::timestamptz, task_state = $3, is_terminal = $4,
                           completed_at = CASE WHEN $4 THEN coalesce(completed_at, now()) ELSE completed_at END,
                           latest_sequence = $5, updated_at = now()
                     WHERE task_id = $6 AND company_id = $7
                    """,
                    [json.dumps(event_json["status"]), status.timestamp.ToJsonString(), TaskState.Name(status.state),
                     is_terminal_a2a_task_state(status.state), sequence, event.task_id, company_id],
                    using="flows",
                )
            else:
                await A2AArtifactProjection.apply_event(company_id, stored_event, sequence)
                _ = await cls.objects.filter(task_id=event.task_id).update(
                    returning=False, latest_sequence=sequence, updated_at=utcnow(),
                )

            _ = await A2ATaskEvent.objects.create(
                instance=A2ATaskEvent(
                    task_event_id=str(uuid4()),
                    company_id=company_id,
                    task_id=event.task_id,
                    event_identity=event_identity,
                    sequence=sequence,
                    event_kind=_event_kind(stored_event),
                    event_json=event_json,
                    source_fingerprint=source_fingerprint,
                    created_at=utcnow(),
                )
            )
            return A2AEventAppendResult(
                event=stored_event,
                sequence=sequence,
                event_identity=event_identity,
                was_created=True,
            )

    @classmethod
    async def list_events_after_sequence_asc(
        cls,
        *,
        company_id: str,
        task_id: str,
        after_sequence: int,
    ) -> list[A2AStoredEvent]:
        """События с sequence в (after_sequence, latest], ORDER BY sequence ASC."""
        if after_sequence < 0:
            raise A2ATaskRepositoryError("after_sequence must be >= 0")
        task_row = await A2ATaskProjection.objects.filter(
            company_id=company_id,
            task_id=task_id,
        ).first()
        if task_row is None:
            raise A2ATaskRepositoryError(f"A2A Task {task_id!r} not found")
        if after_sequence > task_row.latest_sequence:
            raise A2ATaskRepositoryError(
                f"after_sequence {after_sequence} is ahead of task latest_sequence {task_row.latest_sequence}"
            )
        rows = await A2ATaskEvent.list_for_task_by_sequence_asc(
            company_id=company_id, task_id=task_id, after_sequence=after_sequence,
        )
        return [
            A2AStoredEvent(
                sequence=row.sequence,
                event_identity=row.event_identity,
                event=event_from_row(row),
                source_fingerprint=row.source_fingerprint,
                published_at=row.published_at,
            )
            for row in rows
        ]

    @classmethod
    async def snapshots_with_artifacts_by_ordinal_asc(cls, rows: list[A2ATaskProjection]) -> list[tuple[Task, int]]:
        """Read scoped headers, ordered artifacts and their cursor in one MVCC snapshot."""
        if not rows:
            return []
        scopes = [{"task_id": r.task_id, "company_id": r.company_id, "context_id": r.context_id,
                   "owner_user_id": r.owner_user_id, "flow_id": r.flow_id} for r in rows]
        result = await execute_raw(
            """
            SELECT t.task_id, t.latest_sequence, (t.task_json ||
                coalesce((SELECT jsonb_build_object('artifacts', jsonb_agg(a.artifact_json ORDER BY a.ordinal))
                          FROM a2a_artifact_projections a
                          WHERE a.company_id = t.company_id AND a.task_id = t.task_id
                          HAVING count(*) > 0), '{}'::jsonb))::text AS snapshot
            FROM jsonb_to_recordset($1::text::jsonb)
                 AS scope(task_id text, company_id text, context_id text, owner_user_id text, flow_id text)
            JOIN a2a_task_projections t USING (task_id, company_id, context_id, owner_user_id, flow_id)
            """,
            [json.dumps(scopes)], using="flows",
        )
        by_id: dict[str, tuple[Task, int]] = {}
        for record in result:
            data = require_json_object(record, "A2A snapshot")
            cursor = data["latest_sequence"]
            snapshot = data["snapshot"]
            if not isinstance(snapshot, str):
                raise A2ATaskProjectionMismatchError("Invalid A2A snapshot encoding")
            task = task_from_json_dict(parse_json_object(snapshot, "A2A task"))
            if not isinstance(cursor, int) or task.id != data["task_id"]:
                raise A2ATaskProjectionMismatchError("Invalid A2A snapshot identity")
            by_id[task.id] = (task, cursor)
        if len(by_id) != len(rows):
            raise A2ATaskProjectionMismatchError("A2A snapshot scope changed")
        return [by_id[row.task_id] for row in rows]

    async def snapshot(self) -> tuple[Task, int]:
        return (await type(self).snapshots_with_artifacts_by_ordinal_asc([self]))[0]

    @classmethod
    async def any_task_in_company(cls, *, company_id: str, task_id: str) -> Task | None:
        """Первый попавшийся Task компании. Порядка нет. Несколько строк — какая именно, не задано. Нет строки — None. Пустые идентификаторы не проверяются."""
        task_row = await A2ATaskProjection.objects.filter(
            company_id=company_id,
            task_id=task_id,
        ).first()
        if task_row is None:
            return None
        return (await task_row.snapshot())[0]

    @classmethod
    async def require_any_task_with_sequence(cls, *, company_id: str, task_id: str) -> tuple[Task, int]:
        """Первый попавшийся Task и его latest_sequence. Порядка нет. Поток продолжает события со sequence больше возвращённого: ничего не теряется и не применяется дважды. Нет строки — A2ATaskRepositoryError."""
        row = await A2ATaskProjection.objects.filter(
            company_id=company_id,
            task_id=task_id,
        ).first()
        if row is None:
            raise A2ATaskRepositoryError(f"A2A Task {task_id!r} not found")
        return await row.snapshot()

    @classmethod
    async def any_task_for_owner(
        cls,
        *,
        company_id: str,
        owner_user_id: str,
        task_id: str,
    ) -> Task | None:
        """Первый попавшийся Task владельца в компании. Порядка нет. Несколько строк — какая именно, не задано. Нет строки — None. Пустые идентификаторы не проверяются."""
        row = await A2ATaskProjection.objects.filter(
            company_id=company_id,
            owner_user_id=owner_user_id,
            task_id=task_id,
        ).first()
        if row is None:
            return None
        return (await row.snapshot())[0]

    @classmethod
    async def any_task_for_context(
        cls,
        *,
        company_id: str,
        flow_id: str,
        context_id: str,
        task_id: str,
    ) -> Task | None:
        """Task после того, как внешний доступ уже разрешил контекст. Порядка нет. Несколько строк — какая именно, не задано. Нет строки — None. Пустые идентификаторы не проверяются."""
        row = await A2ATaskProjection.objects.filter(
            company_id=company_id,
            flow_id=flow_id,
            context_id=context_id,
            task_id=task_id,
        ).first()
        if row is None:
            return None
        return (await row.snapshot())[0]

    @classmethod
    async def any_task_id_matches_scope(
        cls,
        *,
        company_id: str,
        task_id: str,
        session_id: str,
        flow_id: str,
        context_id: str,
        owner_user_id: str,
    ) -> bool:
        """Первый попавшийся ряд по task_id. Порядка нет. Нет строки — False. Чужой scope — A2ATaskRepositoryError. Совпал — True."""
        row = await A2ATaskProjection.objects.filter(task_id=task_id).first()
        if row is None:
            return False
        row.validate_existing_scope(
            company_id=company_id,
            session_id=session_id,
            flow_id=flow_id,
            context_id=context_id,
            owner_user_id=owner_user_id,
        )
        return True

    @classmethod
    async def require_session_id(cls, *, company_id: str, task_id: str) -> str:
        """Точная сессия исполнения, в том числе для дочернего handoff."""
        row = await cls.objects.filter(company_id=company_id, task_id=task_id).get_or_none()
        if row is None:
            raise A2ATaskRepositoryError(f"A2A Task {task_id!r} not found")
        return row.session_id

    @classmethod
    async def tasks_for_owner_and_total_by_updated_at_desc(
        cls,
        *,
        company_id: str,
        owner_user_id: str,
        flow_id: str,
        task_state: int | None,
        status_timestamp_after: datetime | None = None,
        limit: int,
        offset: int,
    ) -> OffsetPage[A2ATaskProjection]:
        """Окно задач владельца без привязки к контексту (список разговоров), ORDER BY updated_at DESC, task_id DESC. total — число задач фильтра. task_state is None не фильтрует. limit < 1 и offset < 0 — ValueError."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        query = A2ATaskProjection.objects.filter(
            company_id=company_id,
            owner_user_id=owner_user_id,
            flow_id=flow_id,
        )
        if task_state is not None:
            query = query.filter(task_state=TaskState.Name(task_state))
        if status_timestamp_after is not None:
            query = query.filter(status_timestamp__gte=status_timestamp_after)
        total = await query.count()
        rows = await query.order_by("-updated_at", "-task_id").limit(limit).offset(offset).all()
        return OffsetPage[A2ATaskProjection](
            items=[A2ATaskProjection.model_validate(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    @classmethod
    async def tasks_for_owner_context_and_total_by_created_at_asc(
        cls,
        *,
        company_id: str,
        owner_user_id: str,
        flow_id: str,
        context_id: str,
        task_state: int | None,
        status_timestamp_after: datetime | None = None,
        limit: int,
        offset: int,
    ) -> OffsetPage[A2ATaskProjection]:
        """Окно задач владельца одного контекста в хронологии ходов, ORDER BY created_at ASC, task_id ASC. total — число задач фильтра. task_state is None не фильтрует. limit < 1 и offset < 0 — ValueError.

        Порядок — контракт ListTasks(contextId): лента диалога читается в порядке
        создания ходов, updated_at на него не влияет (resume/update старого Task
        не переставляет его в ленте), равные created_at различаются task_id.
        """
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        query = A2ATaskProjection.objects.filter(
            company_id=company_id,
            owner_user_id=owner_user_id,
            flow_id=flow_id,
            context_id=context_id,
        )
        if task_state is not None:
            query = query.filter(task_state=TaskState.Name(task_state))
        if status_timestamp_after is not None:
            query = query.filter(status_timestamp__gte=status_timestamp_after)
        total = await query.count()
        rows = await query.order_by("created_at", "task_id").limit(limit).offset(offset).all()
        return OffsetPage[A2ATaskProjection](
            items=[A2ATaskProjection.model_validate(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    @classmethod
    async def tasks_for_context_and_total_by_created_at_asc(
        cls,
        *,
        company_id: str,
        flow_id: str,
        context_id: str,
        task_state: int | None,
        status_timestamp_after: datetime | None = None,
        limit: int,
        offset: int,
    ) -> OffsetPage[A2ATaskProjection]:
        """Окно одного уже разрешённого контекста в хронологии ходов, ORDER BY created_at ASC, task_id ASC. total — число задач фильтра. task_state is None не фильтрует. limit < 1 и offset < 0 — ValueError.

        Порядок — контракт ListTasks(contextId) для share- и operator-доступа,
        тот же что у owner-варианта метода.
        """
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        query = A2ATaskProjection.objects.filter(
            company_id=company_id,
            flow_id=flow_id,
            context_id=context_id,
        )
        if task_state is not None:
            query = query.filter(task_state=TaskState.Name(task_state))
        if status_timestamp_after is not None:
            query = query.filter(status_timestamp__gte=status_timestamp_after)
        total = await query.count()
        rows = await query.order_by("created_at", "task_id").limit(limit).offset(offset).all()
        return OffsetPage[A2ATaskProjection](
            items=[A2ATaskProjection.model_validate(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    @classmethod
    async def rebuild_task(cls, *, company_id: str, task_id: str) -> Task:
        """Replay the snapshot, event stream and independently appended history."""
        # Both append paths lock the parent first. Read one revision, then
        # release the row lock before doing the protobuf replay.
        async with atomic(using="flows"):
            task_row = await cls.objects.filter(
                company_id=company_id, task_id=task_id
            ).for_update().first()
            if task_row is None:
                raise A2ATaskRepositoryError(f"A2A Task {task_id!r} not found")
            current, _ = await task_row.snapshot()
            rows = await A2ATaskEvent.list_for_task_by_sequence_asc(company_id=company_id, task_id=task_id)
            messages = await A2ATaskMessage.list_for_task_by_ordinal_asc(
                company_id=company_id, task_id=task_id
            )
        if not rows or rows[0].event_kind != A2A_TASK_SNAPSHOT_KIND:
            raise A2ATaskRepositoryError(f"A2A Task {task_id!r} has no snapshot event")
        initial_task = task_from_json_dict(
            require_json_object(rows[0].event_json, "A2ATaskEvent.task")
        )
        projection = TaskProjectionAccumulator(
            task_id=initial_task.id,
            context_id=initial_task.context_id,
        )
        projection.apply(
            TaskStatusUpdateEvent(
                task_id=initial_task.id,
                context_id=initial_task.context_id,
                status=initial_task.status,
            )
        )
        for artifact in initial_task.artifacts:
            projection.apply(
                TaskArtifactUpdateEvent(
                    task_id=initial_task.id,
                    context_id=initial_task.context_id,
                    artifact=artifact,
                    append=False,
                )
            )
        for row in rows[1:]:
            projection.apply(event_from_row(row), event_identity=row.event_identity)
        history: list[Message] = []
        for ordinal, stored in enumerate(messages):
            message = message_from_json_dict(stored.message_json)
            if stored.ordinal != ordinal or stored.message_id != message.message_id:
                raise A2ATaskProjectionMismatchError(f"Invalid message order or identity for {task_id!r}")
            history.append(message)
        if history[:len(initial_task.history)] != list(initial_task.history):
            raise A2ATaskProjectionMismatchError(f"Initial history mismatch for {task_id!r}")
        rebuilt = projection.build_task(
            history=history,
            metadata=initial_task.metadata if initial_task.HasField("metadata") else None,
        )
        if task_to_json_dict(rebuilt) != task_to_json_dict(current):
            raise A2ATaskProjectionMismatchError(
                f"A2A Task projection mismatch for {task_id!r}"
            )
        return rebuilt

def _copy_event(event: TaskProjectionEvent) -> TaskProjectionEvent:
    if isinstance(event, TaskArtifactUpdateEvent):
        snapshot = TaskArtifactUpdateEvent()
        snapshot.CopyFrom(event)
    else:
        snapshot = TaskStatusUpdateEvent()
        snapshot.CopyFrom(event)
    return snapshot

def _enrich_event(
    event: TaskProjectionEvent,
    *,
    event_identity: str,
    sequence: int,
) -> TaskProjectionEvent:
    snapshot = _copy_event(event)
    metadata = (
        mapping_from_struct(snapshot.metadata)
        if snapshot.HasField("metadata")
        else {}
    )
    existing_identity = metadata.get("platformEventId")
    if existing_identity is not None and existing_identity != event_identity:
        raise A2ATaskRepositoryError("A2A event contains conflicting platformEventId")
    existing_sequence = metadata.get("platformSequence")
    if existing_sequence is not None and existing_sequence != sequence:
        raise A2ATaskRepositoryError("A2A event contains conflicting platformSequence")
    metadata["platformEventId"] = event_identity
    metadata["platformSequence"] = sequence
    snapshot.metadata.CopyFrom(struct_from_mapping(metadata))
    return snapshot

def _event_kind(event: TaskProjectionEvent) -> str:
    if isinstance(event, TaskArtifactUpdateEvent):
        return ARTIFACT_UPDATE_KIND
    return STATUS_UPDATE_KIND

def _event_to_json(event: TaskProjectionEvent) -> JsonObject:
    if isinstance(event, TaskArtifactUpdateEvent):
        return artifact_update_to_json_dict(event)
    return status_update_to_json_dict(event)
