"""Contract scope and incident holds. Creating a workspace has no staff approval step."""

from __future__ import annotations

import asyncio
from uuid import uuid4

from oxyde import atomic

from core.db.transaction import is_lock_contention, set_local_lock_timeout
from core.errors.boundary import (
    PlatformAccessDeniedError,
    PlatformConflictError,
    PlatformUnavailableError,
)
from core.models.api_key import ApiKeyRecord, KeyStateConflict
from core.models.identity_models import Company, LegalRecord
from core.utils.time import Instant, format_instant, parse_instant, utcnow


async def check_hold(receipt: LegalRecord, delegated_at: Instant | None) -> str | None:
    latest = await LegalRecord.latest_for_subject_by_recorded_at_desc(receipt.record_id, "workspace_hold")
    if latest is None:
        return None
    data = latest.verified_data()
    if (latest.host != receipt.host or data.get("agreement") != receipt.digest
            or data.get("held") is not False
            or delegated_at is not None and delegated_at <= parse_instant(data.get("restart"))):
        raise PlatformAccessDeniedError("Workspace suspended", error_code="workspace_suspended")
    return latest.digest


_LOCK_BUDGET_SECONDS = 5
_HOLD_ATTEMPTS = 3


async def set_workspace_hold(receipt: LegalRecord, *, actor_id: str, held: bool) -> None:
    """Internal incident response only. No user request or onboarding route can change a hold."""
    deadline = asyncio.get_running_loop().time() + _LOCK_BUDGET_SECONDS
    for attempt in range(_HOLD_ATTEMPTS):
        try:
            await _change_hold(receipt, actor_id, held, deadline)
            return
        except KeyStateConflict as exc:
            if attempt + 1 == _HOLD_ATTEMPTS:
                raise PlatformConflictError("Workspace keys changed during suspension") from exc

        except RuntimeError as exc:
            if not is_lock_contention(exc):
                raise
            raise PlatformUnavailableError("Workspace is busy", error_code="workspace_busy") from exc


async def _limit_wait(deadline: float) -> None:
    remaining_ms = int((deadline - asyncio.get_running_loop().time()) * 1_000)
    if remaining_ms <= 0:
        raise PlatformUnavailableError("Workspace is busy", error_code="workspace_busy")
    await set_local_lock_timeout("shared", remaining_ms)


async def _change_hold(receipt: LegalRecord, actor_id: str, held: bool, deadline: float) -> None:
    async with atomic(using="shared"):
        # Match RouterOperation.lock_admission. Bound the wait inside PostgreSQL:
        # cancelling the Python task alone can leave a driver blocked on rollback.
        await _limit_wait(deadline)
        keys = await ApiKeyRecord.lock_for_authority_by_key_id_asc(receipt.subject_id) if held else []
        if held:
            await _limit_wait(deadline)
        company = await Company.lock_by_id(receipt.subject_id)
        if (receipt.purpose != "accepted" or company.owner_user_id != receipt.actor_id
                or company.metadata.get("agreement_id") != receipt.record_id):
            raise PlatformConflictError("Workspace contract mismatch")
        _ = await receipt.original()
        prior = await LegalRecord.latest_for_subject_by_recorded_at_desc(receipt.record_id, "workspace_hold")
        if (prior is not None and prior.verified_data()["held"] is True) == held:
            return
        revoked = await ApiKeyRecord.revoke_locked_for_authority(company.company_id, actor_id, keys) if held else 0
        _ = await LegalRecord.append(
            record_id=uuid4().hex, actor_id=actor_id, subject_id=receipt.record_id, purpose="workspace_hold",
            host=receipt.host, data={"agreement": receipt.digest, "held": held, "revoked_keys": revoked,
                                    "restart": None if held else format_instant(utcnow())},
        )
