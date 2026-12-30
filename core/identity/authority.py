"""Contract scope and incident holds. Creating a workspace has no staff approval step."""

from __future__ import annotations

from uuid import uuid4

from oxyde import atomic

from core.config.models import LegalRelease
from core.errors.boundary import PlatformAccessDeniedError, PlatformConflictError
from core.models.api_key import ApiKeyRecord
from core.models.identity_models import Company, LegalRecord
from core.types import JsonObject
from core.utils.time import Instant, format_instant, parse_instant, utcnow


def require_party(release: LegalRelease | None, party: JsonObject) -> None:
    kind = party.get("kind")
    if not isinstance(kind, str) or (release is not None and kind not in release.parties):
        raise PlatformAccessDeniedError("Customer category is not approved", error_code="party_not_approved")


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


async def set_workspace_hold(receipt: LegalRecord, *, actor_id: str, held: bool) -> None:
    """Internal incident response only. No user request or onboarding route can change a hold."""
    async with atomic(using="shared"):
        company = await Company.lock_by_id(receipt.subject_id)
        if (receipt.purpose != "accepted" or company.owner_user_id != receipt.actor_id
                or company.metadata.get("agreement_id") != receipt.record_id):
            raise PlatformConflictError("Workspace contract mismatch")
        _ = await receipt.original()
        prior = await LegalRecord.latest_for_subject_by_recorded_at_desc(receipt.record_id, "workspace_hold")
        if (prior is not None and prior.verified_data()["held"] is True) == held:
            return
        revoked = await ApiKeyRecord.revoke_for_authority_by_key_id_asc(company.company_id, actor_id) if held else 0
        _ = await LegalRecord.append(
            record_id=uuid4().hex, actor_id=actor_id, subject_id=receipt.record_id, purpose="workspace_hold",
            host=receipt.host, data={"agreement": receipt.digest, "held": held, "revoked_keys": revoked,
                                    "restart": None if held else format_instant(utcnow())},
        )
