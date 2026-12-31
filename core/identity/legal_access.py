"""One admission rule for the operator, a workspace and its participants."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from core.config.models import LegalRelease, PlatformBrandConfig
from core.errors.boundary import PlatformAccessDeniedError, PlatformUnavailableError
from core.identity.authority import check_hold
from core.identity.company_membership import SYSTEM_ACTOR_USER_ID
from core.models.agreement_models import Party
from core.models.identity_models import (
    SYSTEM_COMPANY_ID,
    Company,
    LegalRecord,
    is_platform_user_id,
)
from core.models.identity_models.legal_record import document_digest
from core.platform_brand.resolver import require_brand_resolver, resolve_brand, resolve_brand_domain
from core.types import JsonObject, parse_json_object
from core.utils.time import Instant, utcnow

if TYPE_CHECKING:
    from core.billing.router import RouterAdmission
    from core.models.context_models import Context


@lru_cache(maxsize=32)
def _edition(scope: str, name: str, details: str, documents_in_scope: tuple[str, ...]) -> str:
    translations = Path(__file__).resolve().parents[1] / "i18n" / "translations"
    documents = [scope, name, details]
    for locale in ("ru", "en"):
        for namespace in documents_in_scope:
            path = translations / locale / f"{namespace}.json"
            text = path.read_text(encoding="utf-8")
            if namespace == "platform":
                text = json.dumps(parse_json_object(text)["agreement"], ensure_ascii=False)
            documents.append(text)
    return document_digest(json.dumps(documents, ensure_ascii=False))


def edition(domain: str, brand: PlatformBrandConfig) -> str:
    return _edition(domain, brand.platform_name, brand.legal.model_dump_json(),
                    ("terms", "privacy", "cookies", "platform", "cookie_consent"))


def analytics_edition(brand: PlatformBrandConfig) -> str:
    """A different provider account or notice needs a new opt-in. The host is checked separately."""
    return _edition(brand.public_site.yandex_metrika_id or "", brand.platform_name, brand.legal.model_dump_json(),
                    ("cookies", "cookie_consent"))


def current_release(release: LegalRelease, digest: str, *, payments: bool) -> bool:
    return (
        release.approved_at <= utcnow() < release.expires_at
        and release.terms_sha256 == digest
        and (not payments or release.payments is not None)
    )


async def published_edition(host: str) -> str:
    """Identify the actual public text independently of the operator's audit archive."""
    return await asyncio.to_thread(edition, resolve_brand_domain(host), resolve_brand(host))


async def require_release(host: str) -> LegalRelease | None:
    """Restricted data transfers and seller publication have separate operational requirements."""
    server = require_brand_resolver().server
    domain = resolve_brand_domain(host)
    release = server.legal_releases.get(domain)
    if release is None and server.env in ("test", "development"):
        return None
    if release is not None and current_release(
        release, await published_edition(host), payments=False,
    ):
        return release
    raise PlatformUnavailableError("Release evidence is missing or outdated", error_code="legal_release_required")


@dataclass(frozen=True, slots=True)
class VerifiedAgreement:
    receipt: LegalRecord
    original: LegalRecord
    access_revision: str | None

    @property
    def party(self) -> Party:
        return Party.model_validate(self.original.verified_data()["party"])


async def _check_original(
    receipt: LegalRecord, *, lock: bool = False, delegated_at: Instant | None = None,
) -> VerifiedAgreement:
    original = await receipt.original()
    server = require_brand_resolver().server
    if server.env not in ("test", "development"):
        terms = original.verified_data()
        if terms.get("environment") != server.env or not terms.get("edition"):
            raise PlatformAccessDeniedError("Test agreement", error_code="agreement_required")
    revision = None
    if receipt.purpose == "accepted":
        if lock:
            _ = await Company.lock_by_id(receipt.subject_id)
        revision = await check_hold(receipt, delegated_at)
    return VerifiedAgreement(receipt, original, revision)


async def agreement_for(
    company: Company, *, lock: bool = False, delegated_at: Instant | None = None,
) -> VerifiedAgreement:
    """User-editable metadata is only an index. Check the original actor, receipt and activation."""
    receipt_id = company.metadata.get("agreement_id")
    if isinstance(receipt_id, str) and receipt_id.startswith("accepted:"):
        receipt = await LegalRecord.get(receipt_id)
        if (receipt and receipt.purpose == "accepted" and receipt.subject_id == company.company_id
                and receipt.actor_id == company.owner_user_id):
            verified = await _check_original(receipt, lock=lock, delegated_at=delegated_at)
            activated = await LegalRecord.get(f"activated:{company.company_id}")
            if (activated and activated.purpose == "activated"
                    and activated.actor_id == receipt.actor_id and activated.host == receipt.host
                    and activated.subject_id == receipt.subject_id
                    and activated.verified_data().get("offer_id") == verified.original.record_id):
                return verified
    raise PlatformAccessDeniedError("Workspace agreement required", error_code="agreement_required")


async def check_workspace(
    company: Company, actor_id: str | None, *, domain: str | None = None, delegated_at: Instant | None = None,
) -> str | None:
    """Return the contract domain after validation. Membership and OpenFGA are separate checks."""
    if company.company_id == SYSTEM_COMPANY_ID:
        return
    if company.status != "active":
        raise PlatformAccessDeniedError("Inactive workspace", error_code="agreement_required")
    if "agreement_id" not in company.metadata and require_brand_resolver().server.env in ("test", "development"):
        return
    receipt = (await agreement_for(company, delegated_at=delegated_at)).receipt
    if domain is not None and domain != receipt.host:
        raise PlatformAccessDeniedError("Wrong contract domain", error_code="agreement_required")
    if (actor_id is not None and is_platform_user_id(actor_id)
            and actor_id not in (receipt.actor_id, SYSTEM_ACTOR_USER_ID)):
        joined = await LegalRecord.joined_by_recorded_at_desc(actor_id, receipt.subject_id, receipt.host)
        if not joined:
            raise PlatformAccessDeniedError("Personal terms required", error_code="agreement_required")
        _ = await _check_original(joined)
    return receipt.host


async def current_workspace(
    company_id: str, actor_id: str | None = None, *, delegated_at: Instant | None = None, lock: bool = False,
) -> Company:
    """Reload a queued or delegated operation. The caller still enforces the operation's permissions."""
    company = await Company.lock_by_id(company_id) if lock else await Company.get(company_id)
    if company is None:
        raise PlatformAccessDeniedError("Workspace unavailable", error_code="agreement_required")
    _ = await check_workspace(company, actor_id, delegated_at=delegated_at)
    if (actor_id and actor_id != SYSTEM_ACTOR_USER_ID and company.company_id != SYSTEM_COMPANY_ID
            and "agreement_id" in company.metadata and is_platform_user_id(actor_id)
            and not company.members.get(actor_id)):
        raise PlatformAccessDeniedError("Membership required")
    return company


@dataclass(frozen=True, slots=True)
class ExecutionWatch:
    """Pin immutable evidence only. A workspace can be suspended between calls."""

    receipt: LegalRecord
    issued_at: Instant

    @classmethod
    async def open(cls, company: Company, issued_at: Instant) -> ExecutionWatch:
        agreement = await agreement_for(company, delegated_at=issued_at)
        return cls(agreement.receipt, issued_at)

    async def check(self) -> None:
        _ = await check_hold(self.receipt, self.issued_at)


async def refresh_execution(context: Context, *, initiator: str | None = None) -> Context:
    """A saved context identifies work, but never authorizes it on its own."""
    if context.active_company is None:
        raise PlatformAccessDeniedError("Workspace required for queued work")
    if context.active_company.company_id == SYSTEM_COMPANY_ID:
        return context
    actor = initiator or (None if context.user.attributes.get("runtime_identity") is True else context.user.user_id)
    context.active_company = await current_workspace(
        context.active_company.company_id, actor, delegated_at=context.issued_at,
    )
    return context


def route_digest(request: RouterAdmission, network_path: JsonObject | None) -> str:
    """Bind the approval to the actual recipient and route, excluding prompts and request IDs."""
    route = request.model_dump(mode="json", include={
        "company_id", "project_id", "connection_revision", "endpoint", "model_id",
        "model_selection", "cost_origin", "unit_provider", "free_provider",
    })
    route["path"] = network_path
    return document_digest(json.dumps(route, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


async def check_model_route(
    company: Company, request: RouterAdmission, network_path: JsonObject | None,
) -> None:
    domain = await check_workspace(company, request.user_id)
    if company.company_id == SYSTEM_COMPANY_ID:
        domain = require_brand_resolver().primary_platform_domain
    if domain is None:
        return
    release = await require_release(domain)
    if release is not None and route_digest(request, network_path) not in release.ai_routes:
        raise PlatformAccessDeniedError("Unapproved model route", error_code="model_route_not_approved")
