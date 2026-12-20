"""
Предложения и решения пользователя для Lara и подключённых агентов.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import ClassVar, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from core.clients.redis_client import RedisClient
from core.logging import get_logger
from core.types import JsonObject
from core.utils.time import InstantText, utcnow_iso

logger = get_logger(__name__)

ACTION_SCHEMA_VERSION = "1.0.0"

_APPLY_CONTENTION_POLL_SEC = 0.025
_APPLY_CONTENTION_MAX_POLLS = 400

# A proposal can expire during a write. Do not let a new preview reuse its key
# until the decision has finished. Only the current lease may publish or unlock.
_PREVIEW = """
if redis.call('EXISTS', KEYS[1], KEYS[2]) > 0 then return 0 end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
return 1
"""
_FINISH = """
if redis.call('GET', KEYS[2]) ~= ARGV[1] then return 0 end
if ARGV[2] then redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3]) end
return redis.call('DEL', KEYS[2])
"""


class ActionOwner(BaseModel):
    """Владелец pending-action: ровно тот runtime-контекст, которому разрешён apply/reject."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    company_id: str
    user_id: str
    context_id: str


class PendingAction(BaseModel):
    """Канонический контракт confirm-first действия Lara, сохраняемый в Redis."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    schema_version: str = ACTION_SCHEMA_VERSION
    action_id: str
    pending_action_id: str
    action_kind: Literal["apply"] = "apply"
    idempotency_key: str
    status: Literal["previewed", "applied", "rejected"]
    requires_confirmation: bool
    capability: str
    operation: str
    target: JsonObject = Field(default_factory=dict)
    payload: JsonObject = Field(default_factory=dict)
    preview: JsonObject = Field(default_factory=dict)
    risk: str
    owner: ActionOwner
    created_at: InstantText
    updated_at: InstantText
    result: JsonObject | None = None
    applied_at: InstantText | None = None
    rejected_at: InstantText | None = None
    reject_reason: str | None = None


ApplyFn = Callable[[PendingAction], Awaitable[JsonObject]]


class ActionEngine:
    """Серверные предложения с проверкой владельца и однократным выбором решения."""

    def __init__(self, redis_client: RedisClient, ttl_seconds: int = 3600):
        self._redis: RedisClient = redis_client
        self._ttl_seconds: int = ttl_seconds

    @staticmethod
    def _pending_key(company_id: str, pending_action_id: str) -> str:
        return f"assistant:pending_action:{company_id}:{pending_action_id}"

    @staticmethod
    def _apply_lock_key(company_id: str, pending_action_id: str) -> str:
        return f"assistant:pending_apply_lock:{company_id}:{pending_action_id}"

    @staticmethod
    def _validate_owner(
        action: PendingAction, company_id: str, user_id: str, context_id: str
    ) -> None:
        owner = action.owner
        if owner.company_id != company_id:
            raise PermissionError("Pending action company mismatch")
        if owner.user_id != user_id:
            raise PermissionError("Pending action user mismatch")
        if owner.context_id != context_id:
            raise PermissionError("Pending action context mismatch")

    async def preview_action(
        self,
        *,
        company_id: str,
        user_id: str,
        context_id: str,
        capability: str,
        operation: str,
        target: JsonObject,
        payload: JsonObject,
        preview: JsonObject,
        risk: str,
        requires_confirmation: bool = True,
        idempotency_key: str | None = None,
        proposal_id: str | None = None,
        valid_seconds: int | None = None,
    ) -> PendingAction:
        if not company_id:
            raise ValueError("company_id is required")
        if not user_id:
            raise ValueError("user_id is required")
        if not context_id:
            raise ValueError("context_id is required")
        if not capability:
            raise ValueError("capability is required")
        if not operation:
            raise ValueError("operation is required")
        action_id = str(uuid4())
        pending_action_id = proposal_id or str(uuid4())
        lifetime = self._ttl_seconds if valid_seconds is None else valid_seconds
        if not 0 < lifetime <= self._ttl_seconds:
            raise ValueError("Invalid proposal lifetime")
        resolved_idempotency_key = idempotency_key or action_id
        now_iso = utcnow_iso()
        action = PendingAction(
            action_id=action_id,
            pending_action_id=pending_action_id,
            idempotency_key=resolved_idempotency_key,
            status="previewed",
            requires_confirmation=requires_confirmation,
            capability=capability,
            operation=operation,
            target=target,
            payload=payload,
            preview=preview,
            risk=risk,
            owner=ActionOwner(
                company_id=company_id,
                user_id=user_id,
                context_id=context_id,
            ),
            created_at=now_iso,
            updated_at=now_iso,
        )
        key = self._pending_key(company_id, pending_action_id)
        if not await self._redis.eval(
            _PREVIEW,
            2,
            key,
            self._apply_lock_key(company_id, pending_action_id),
            action.model_dump_json(),
            lifetime,
        ):
            previous = await self.get_action(
                company_id=company_id, pending_action_id=pending_action_id
            )
            self._validate_owner(previous, company_id, user_id, context_id)
            if (
                previous.capability != capability
                or previous.operation != operation
                or previous.target != target
                or previous.payload != payload
                or previous.preview != preview
                or previous.requires_confirmation != requires_confirmation
                or previous.risk != risk
                or previous.idempotency_key != resolved_idempotency_key
            ):
                raise ValueError("Proposal conflicts with an existing action")
            return previous
        logger.info(
            "actions.previewed",
            action_id=action_id,
            pending_action_id=pending_action_id,
            capability=capability,
            operation=operation,
        )
        return action

    async def get_action(self, *, company_id: str, pending_action_id: str) -> PendingAction:
        key = self._pending_key(company_id, pending_action_id)
        raw = await self._redis.get(key)
        if raw is None:
            raise ValueError(f"Pending action '{pending_action_id}' not found or expired")
        return PendingAction.model_validate_json(raw)

    async def decide_action(
        self,
        *,
        company_id: str,
        user_id: str,
        context_id: str,
        pending_action_id: str,
        apply_fn: ApplyFn | None,
        idempotency_key: str | None = None,
        expected_version: str | None = None,
        reason: str | None = None,
    ) -> PendingAction:
        """One decision per preview. Only approvals carry an effect to perform."""
        key = self._pending_key(company_id, pending_action_id)
        lock = self._apply_lock_key(company_id, pending_action_id)
        lease = str(uuid4())
        decision = "rejected" if apply_fn is None else "applied"

        async def current() -> PendingAction:
            action = await self.get_action(
                company_id=company_id, pending_action_id=pending_action_id
            )
            self._validate_owner(action, company_id, user_id, context_id)
            if expected_version is not None and action.action_id != expected_version:
                raise ValueError("Expired decision")
            if action.status not in ("previewed", decision):
                raise ValueError(f"Conflicting pending action status: {action.status}")
            if idempotency_key is not None and action.idempotency_key != idempotency_key:
                if action.status == "applied":
                    raise ValueError("idempotency_key mismatch for already applied action")
                raise ValueError("idempotency_key mismatch")
            return action

        if not await self._redis.set_nx(lock, lease, self._ttl_seconds):
            for _ in range(_APPLY_CONTENTION_MAX_POLLS):
                await asyncio.sleep(_APPLY_CONTENTION_POLL_SEC)
                action = await current()
                if action.status == decision:
                    return action
            raise ValueError("Timeout waiting for concurrent decision")

        saved = False
        try:
            action = await current()
            if action.status == decision:
                return action
            result = await apply_fn(action) if apply_fn is not None else None
            now = utcnow_iso()
            action = action.model_copy(
                update={
                    "status": decision,
                    "updated_at": now,
                    "result": result,
                    "applied_at": now if apply_fn is not None else None,
                    "rejected_at": now if apply_fn is None else None,
                    "reject_reason": (reason or "rejected_by_user") if apply_fn is None else None,
                }
            )
            saved = (
                await self._redis.eval(
                    _FINISH, 2, key, lock, lease, action.model_dump_json(), self._ttl_seconds
                )
                == 1
            )
            if not saved:
                raise RuntimeError("Lost decision lease")
            logger.info(
                "actions.decided",
                action_id=action.action_id,
                pending_action_id=pending_action_id,
                decision=decision,
            )
            return action
        finally:
            if not saved:
                _ = await self._redis.eval(_FINISH, 2, key, lock, lease)
