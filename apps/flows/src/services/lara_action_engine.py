"""
Единый Action Engine для Lara (confirm-first lifecycle).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import ClassVar, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from core.logging import get_logger
from core.types import JsonObject
from core.utils.time import utcnow_iso

logger = get_logger(__name__)

ACTION_SCHEMA_VERSION = "1.0.0"

_APPLY_LOCK_TTL_SECONDS = 120
_APPLY_CONTENTION_POLL_SEC = 0.025
_APPLY_CONTENTION_MAX_POLLS = 80


class LaraActionRedisClient(Protocol):
    async def get(self, key: str) -> str | None: ...

    async def set(self, key: str, value: str, *, ttl: int) -> bool: ...

    async def set_nx(self, key: str, value: str, ttl_seconds: int) -> bool: ...

    async def delete(self, *keys: str) -> int: ...


class LaraActionOwner(BaseModel):
    """Владелец pending-action: ровно тот runtime-контекст, которому разрешён apply/reject."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    company_id: str
    user_id: str
    context_id: str


class LaraPendingAction(BaseModel):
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
    owner: LaraActionOwner
    created_at: str
    updated_at: str
    result: JsonObject | None = None
    applied_at: str | None = None
    rejected_at: str | None = None
    reject_reason: str | None = None


LaraApplyFn = Callable[[LaraPendingAction], Awaitable[JsonObject]]


class LaraActionEngine:
    """Серверный движок действий Lara c pending-actions в Redis."""

    def __init__(self, redis_client: LaraActionRedisClient, ttl_seconds: int = 3600):
        self._redis: LaraActionRedisClient = redis_client
        self._ttl_seconds: int = ttl_seconds

    @staticmethod
    def _pending_key(company_id: str, pending_action_id: str) -> str:
        return f"assistant:pending_action:{company_id}:{pending_action_id}"

    @staticmethod
    def _apply_lock_key(company_id: str, pending_action_id: str) -> str:
        return f"assistant:pending_apply_lock:{company_id}:{pending_action_id}"

    @staticmethod
    def _validate_owner(
        action: LaraPendingAction, company_id: str, user_id: str, context_id: str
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
    ) -> LaraPendingAction:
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
        pending_action_id = str(uuid4())
        resolved_idempotency_key = idempotency_key or action_id
        now_iso = utcnow_iso()
        action = LaraPendingAction(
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
            owner=LaraActionOwner(
                company_id=company_id,
                user_id=user_id,
                context_id=context_id,
            ),
            created_at=now_iso,
            updated_at=now_iso,
        )
        key = self._pending_key(company_id, pending_action_id)
        is_saved = await self._redis.set(key, action.model_dump_json(), ttl=self._ttl_seconds)
        if not is_saved:
            raise RuntimeError("Failed to persist pending action")
        logger.info(
            "flows.lara_action_previewed",
            action_id=action_id,
            pending_action_id=pending_action_id,
            capability=capability,
            operation=operation,
        )
        return action

    async def get_action(self, *, company_id: str, pending_action_id: str) -> LaraPendingAction:
        key = self._pending_key(company_id, pending_action_id)
        raw = await self._redis.get(key)
        if raw is None:
            raise ValueError(f"Pending action '{pending_action_id}' not found or expired")
        return LaraPendingAction.model_validate_json(raw)

    async def _wait_apply_or_raise_contention(
        self,
        *,
        company_id: str,
        user_id: str,
        context_id: str,
        pending_action_id: str,
        idempotency_key: str | None,
    ) -> LaraPendingAction:
        for _ in range(_APPLY_CONTENTION_MAX_POLLS):
            await asyncio.sleep(_APPLY_CONTENTION_POLL_SEC)
            action = await self.get_action(
                company_id=company_id, pending_action_id=pending_action_id
            )
            self._validate_owner(action, company_id, user_id, context_id)
            if action.status == "applied":
                if idempotency_key and action.idempotency_key != idempotency_key:
                    raise ValueError("idempotency_key mismatch for already applied action")
                return action
            if action.status != "previewed":
                raise ValueError(f"Unsupported pending action status: {action.status}")
        raise ValueError("Timeout waiting for concurrent Lara pending-action apply")

    async def apply_action(
        self,
        *,
        company_id: str,
        user_id: str,
        context_id: str,
        pending_action_id: str,
        idempotency_key: str | None,
        apply_fn: LaraApplyFn,
    ) -> LaraPendingAction:
        lock_key = self._apply_lock_key(company_id, pending_action_id)
        lock_ok = await self._redis.set_nx(lock_key, "1", _APPLY_LOCK_TTL_SECONDS)
        if not lock_ok:
            return await self._wait_apply_or_raise_contention(
                company_id=company_id,
                user_id=user_id,
                context_id=context_id,
                pending_action_id=pending_action_id,
                idempotency_key=idempotency_key,
            )
        try:
            action = await self.get_action(
                company_id=company_id, pending_action_id=pending_action_id
            )
            self._validate_owner(action, company_id, user_id, context_id)

            if action.status == "applied":
                if idempotency_key and action.idempotency_key != idempotency_key:
                    raise ValueError("idempotency_key mismatch for already applied action")
                return action
            if action.status != "previewed":
                raise ValueError(f"Unsupported pending action status: {action.status}")

            resolved_idempotency_key = idempotency_key or action.idempotency_key
            if resolved_idempotency_key != action.idempotency_key:
                raise ValueError("idempotency_key mismatch")

            result = await apply_fn(action)
            now_iso = utcnow_iso()
            action = action.model_copy(
                update={
                    "status": "applied",
                    "result": result,
                    "applied_at": now_iso,
                    "updated_at": now_iso,
                }
            )
            key = self._pending_key(company_id, pending_action_id)
            is_saved = await self._redis.set(key, action.model_dump_json(), ttl=self._ttl_seconds)
            if not is_saved:
                raise RuntimeError("Failed to persist applied action")
            logger.info("flows.lara_action_applied", action_id=action.action_id, pending_action_id=pending_action_id)
            return action
        finally:
            _ = await self._redis.delete(lock_key)

    async def reject_action(
        self,
        *,
        company_id: str,
        user_id: str,
        context_id: str,
        pending_action_id: str,
        reason: str | None = None,
    ) -> LaraPendingAction:
        lock_key = self._apply_lock_key(company_id, pending_action_id)
        if not await self._redis.set_nx(lock_key, "1", _APPLY_LOCK_TTL_SECONDS):
            raise ValueError("A decision is already in progress")
        try:
            action = await self.get_action(company_id=company_id, pending_action_id=pending_action_id)
            self._validate_owner(action, company_id, user_id, context_id)
            if action.status == "rejected":
                return action
            if action.status == "applied":
                raise ValueError("Applied action cannot be rejected")
            now_iso = utcnow_iso()
            action = action.model_copy(
                update={
                    "status": "rejected",
                    "rejected_at": now_iso,
                    "updated_at": now_iso,
                    "reject_reason": reason or "rejected_by_user",
                }
            )
            key = self._pending_key(company_id, pending_action_id)
            is_saved = await self._redis.set(key, action.model_dump_json(), ttl=self._ttl_seconds)
            if not is_saved:
                raise RuntimeError("Failed to persist rejected action")
            logger.info(
                "flows.lara_action_rejected",
                action_id=action.action_id,
                pending_action_id=pending_action_id,
                reason=action.reject_reason,
            )
            return action
        finally:
            _ = await self._redis.delete(lock_key)
