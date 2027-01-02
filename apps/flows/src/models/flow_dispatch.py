"""Транзакционная очередь запусков FLOWS. TaskIQ доставляет только ссылку."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Annotated, ClassVar, Self
from uuid import uuid4

from a2a.types import Task
from oxyde import Field as DbField
from oxyde import Index, atomic
from pydantic import ConfigDict, Field, PlainSerializer, field_validator

from apps.flows.src.a2a.ingress_message import (
    canceled_event,
    resolve_ingress_input_message,
    submitted_task,
)
from apps.flows.src.models.a2a_projection import A2ATaskProjection, fingerprint_proto
from apps.flows.src.models.client_tool_wave import ClientToolWave
from core.a2a import is_interrupted_a2a_task_state
from core.a2a.client_tools import client_tool_results_from_message
from core.a2a.codec import A2AMessage
from core.errors.boundary import PlatformAccessDeniedError, PlatformUnavailableError
from core.files.file_ref import FileRef
from core.identity.legal_access import refresh_execution
from core.models import StrictBaseModel
from core.models.context_models import Context
from core.models.platform_model import PlatformModel, instant_field
from core.secrets.crypto import decrypt_secret, encrypt_secret
from core.types import JsonObject, require_json_object
from core.utils.time import utcnow

_DELIVERY_INTERVAL = timedelta(seconds=30)


type TurnCheck = Callable[[], Awaitable[None]]


class FlowRun(StrictBaseModel):
    """Команда исполнения хода или продолжения, сформированная на стороне отправителя."""

    model_config: ClassVar[ConfigDict] = ConfigDict(arbitrary_types_allowed=True)

    flow_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    context_id: str = Field(min_length=1)
    content: str
    context: Annotated[Context, PlainSerializer(Context.to_dict, when_used="json")] = Field(repr=False)
    background_kind: str
    branch_id: str = "default"
    channel: str = "a2a"
    metadata: JsonObject | None = None
    message: A2AMessage | None = None
    is_resume: bool = False
    files: list[FileRef] = Field(default_factory=list)
    trace_context: JsonObject | None = None
    initiator_user_id: str | None = None
    schedule_task_id: str | None = None
    flow_config_version: str | None = Field(default=None, min_length=1)
    trial_version: str | None = Field(default=None, min_length=1)

    @field_validator("context", mode="before")
    @classmethod
    def saved_context(cls, value: Context | JsonObject) -> Context:
        if isinstance(value, Context):
            return value
        return Context.from_dict(require_json_object(value, "FlowRun.context"))


class FlowDispatch(PlatformModel):
    """До приёма воркером хранит зашифрованную команду, после — квитанцию входа."""

    __database_alias__: ClassVar[str | None] = "flows"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "flow_dispatches"
        indexes: list[Index] = [
            Index(["deliver_at"]),
            Index(["task_id", "message_id"], unique=True),
        ]

    dispatch_id: str = DbField(db_pk=True)
    session_id: str = DbField()
    task_id: str = DbField()
    background_kind: str = DbField()
    message_id: str | None = DbField(default=None)
    message_hash: str | None = DbField(default=None)
    command_encrypted: str | None = DbField(default=None, db_type="TEXT", repr=False)
    deliver_at: datetime | None = instant_field(default=None)

    @classmethod
    async def stage(cls, run: FlowRun) -> Self:
        """Внутренняя доставка без нового пользовательского хода."""
        if run.message is not None:
            raise ValueError("A2A messages require FlowDispatch.accept_turn")
        return await cls._stage(run)

    @classmethod
    async def stage_client_tool_deadline(cls, run: FlowRun, *, parked_at: datetime) -> Self | None:
        """Дедлайн и зашифрованное поручение фиксируются вместе. Повтор доставки ведёт relay."""
        async with atomic(using="flows"):
            if not await ClientToolWave.accept_deadline(task_id=run.task_id, parked_at=parked_at):
                return None
            return await cls._stage(run)

    @classmethod
    async def _stage(cls, run: FlowRun) -> Self:
        message = run.message
        return await cls.objects.create(
            dispatch_id=str(uuid4()),
            session_id=run.session_id,
            task_id=run.task_id,
            background_kind=run.background_kind,
            message_id=message.message_id if message is not None else None,
            message_hash=fingerprint_proto(message) if message is not None else None,
            command_encrypted=encrypt_secret(run.model_dump_json()),
            deliver_at=utcnow() + _DELIVERY_INTERVAL,
        )

    @classmethod
    async def accept_turn(
        cls, run: FlowRun, *,
        execution_branch_id: str | None = None,
        before_accept: TurnCheck | None = None,
    ) -> tuple[Task, int | None, Self | None]:
        """Одна транзакция для Task, истории, курсора ответа и поручения воркеру."""
        if run.message is None:
            raise ValueError("A2A ingress requires a message")
        if run.context.active_company is None:
            raise ValueError("A2A requires active_company for durable A2A projection")
        company_id = run.context.active_company.company_id
        message = run.message
        if not message.message_id.strip():
            raise ValueError("A2A messageId is required")
        owner = run.initiator_user_id if run.initiator_user_id is not None else run.context.user.user_id
        incoming = resolve_ingress_input_message(message, run.content, run.task_id)
        async with atomic(using="flows"):
            if before_accept is not None:
                await before_accept()
            row = await A2ATaskProjection.objects.filter(task_id=run.task_id).for_update().get_or_none()
            if row is None:
                if incoming is None:
                    raise ValueError("client-tool-results: expected an existing task")
                snapshot = submitted_task(run.task_id, run.context_id, incoming)
                created = await A2ATaskProjection.ensure_task(
                    company_id=company_id, session_id=run.session_id, flow_id=run.flow_id,
                    owner_user_id=owner, task=snapshot, execution_branch_id=execution_branch_id,
                    flow_config_version=run.trial_version or run.flow_config_version,
                    input_message_id=incoming.message_id,
                )
                row = await A2ATaskProjection.objects.filter(task_id=run.task_id).for_update().get()
                if created:
                    dispatch = await cls._stage(run)
                    task, sequence = await row.snapshot()
                    return task, sequence, dispatch
            row.validate_existing_scope(
                company_id=company_id, session_id=run.session_id, flow_id=run.flow_id,
                context_id=run.context_id, owner_user_id=owner,
            )
            current, _ = await row.snapshot()
            previous = await cls.objects.filter(
                task_id=run.task_id, message_id=message.message_id,
            ).get_or_none()
            if previous is not None:
                if previous.message_hash != fingerprint_proto(message):
                    raise ValueError("A2A messageId already used with different content")
                closed = row.is_terminal or is_interrupted_a2a_task_state(current.status.state)
                return current, None if closed else row.latest_sequence, None
            if row.is_terminal:
                raise ValueError("A terminal A2A task cannot accept a new message")
            if incoming is None:
                batch = client_tool_results_from_message(message)
                if batch is None:
                    raise ValueError("client-tool-results: missing results")
                await ClientToolWave.accept_results(
                    task_id=run.task_id, company_id=company_id, session_id=run.session_id, batch=batch,
                )
            elif row.input_message_id != incoming.message_id:
                incoming.task_id = run.task_id
                incoming.context_id = run.context_id
                current = await A2ATaskProjection.append_ingress_user_message(
                    company_id=company_id, task_id=run.task_id, message=incoming,
                )
            dispatch = await cls._stage(run)
            return current, row.latest_sequence, dispatch

    @classmethod
    async def claim(cls, *, session_id: str, dispatch_id: str) -> FlowRun | None:
        """Под блокировкой принимает доставку ровно один воркер с мьютексом сессии."""
        async with atomic(using="flows"):
            row = await cls.objects.filter(
                dispatch_id=dispatch_id, session_id=session_id,
            ).for_update().get_or_none()
            if row is None or row.command_encrypted is None:
                return None
            run = FlowRun.model_validate_json(decrypt_secret(row.command_encrypted))
            if run.session_id != session_id or run.task_id != row.task_id:
                raise ValueError("Flow dispatch identity mismatch")
            if row.message_id is None:
                _ = await cls.objects.filter(dispatch_id=dispatch_id).delete()
            else:
                _ = await cls.objects.filter(dispatch_id=dispatch_id).update(
                    returning=False, using="flows", command_encrypted=None, deliver_at=None,
                )
            if await A2ATaskProjection.objects.filter(task_id=row.task_id, is_terminal=True).exists():
                return None
            allowed = await cls.admit_execution(
                run.context, task_id=run.task_id, context_id=run.context_id, initiator=run.initiator_user_id,
            )
            return run if allowed else None

    @staticmethod
    async def admit_execution(
        context: Context, *, task_id: str, context_id: str, initiator: str | None = None,
    ) -> bool:
        """Check before a continuation fetches artifacts, publishes an operator reply or starts work."""
        if context.active_company is None:
            raise ValueError("Flow dispatch requires a company")
        company_id = context.active_company.company_id
        try:
            _ = await refresh_execution(context, initiator=initiator)
        except (PlatformAccessDeniedError, PlatformUnavailableError):
            # Commit the terminal event in the caller's transaction. The outbox delivers it.
            if not await A2ATaskProjection.objects.filter(
                company_id=company_id, task_id=task_id, is_terminal=True,
            ).exists():
                _ = await A2ATaskProjection.append_event(
                    company_id=company_id, event_identity=f"terminal:{task_id}:canceled",
                    event=canceled_event(task_id, context_id),
                )
            return False
        return True

    @classmethod
    async def reserve_due_by_deliver_at_asc(cls, *, now: datetime, limit: int = 50) -> list[Self]:
        """Короткая аренда повторной доставки. Сетевой вызов выполняется после commit."""
        async with atomic(using="flows"):
            rows = await cls.objects.filter(deliver_at__lte=now).order_by(
                "deliver_at"
            ).limit(limit).for_update().all()
            if rows:
                _ = await cls.objects.filter(dispatch_id__in=[row.dispatch_id for row in rows]).update(
                    returning=False, using="flows", deliver_at=now + _DELIVERY_INTERVAL,
                )
            return list(rows)
