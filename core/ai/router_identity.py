"""Validate a single short-lived Router decision before using its policy or request."""

from dataclasses import dataclass
from time import monotonic, time
from typing import Literal

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import Field, StrictBool, StrictInt, TypeAdapter

from core.authz.company_grants import CompanyGrants, company_grant_scope
from core.authz.models import AuthzObject, AuthzSubject
from core.billing.router import Digest
from core.capabilities.tokens import SignedClaims, verify_signed_claims
from core.config.router_egress import ProviderEgress
from core.models.api_key import ApiKeyRecord, RouterKeyAccess
from core.models.base import StrictBaseModel

_ENVELOPE = TypeAdapter(str)


class InvalidRouterKey(Exception):
    """Unknown, revoked or expired. Never return the presented value."""


class PublishedTarget(StrictBaseModel):
    target_id: Digest
    connection_revision: Digest
    network_mode: ProviderEgress


class AdmissionPlan(StrictBaseModel):
    release: str = Field(min_length=1, max_length=128)
    publication_id: str = Field(pattern=r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")
    scope_digest: Digest
    selection_digest: Digest | None
    settlement_digest: Digest | None = None
    targets: list[PublishedTarget] = Field(min_length=1, max_length=4)


class _Decision(SignedClaims):
    audience: Literal["router-admission-v1"]
    action: Literal["admit", "reconnect", "catalog"]
    request: str
    snapshot: str
    previous: StrictBool
    scope: str
    epoch: StrictInt
    plan: AdmissionPlan | None = None


@dataclass(frozen=True, slots=True)
class ApplicationIdentity:
    record: RouterKeyAccess
    previous: bool
    grants: CompanyGrants
    plan: AdmissionPlan | None = None

    @classmethod
    def verify(
        cls, issuer: Ed25519PublicKey | None, action: str, wire: bytearray,
    ) -> tuple["ApplicationIdentity", str]:
        if issuer is None:
            raise InvalidRouterKey
        try:
            signed = _ENVELOPE.validate_json(wire, strict=True)
            decision = verify_signed_claims(signed, _Decision, issuer)
            record = RouterKeyAccess.from_snapshot(decision.snapshot, monotonic())
        except ValueError as exc:
            raise InvalidRouterKey from exc
        scope = company_grant_scope(AuthzObject.company(record.company_id), AuthzSubject.user(record.created_by))
        if (decision.action != action or decision.scope != scope or decision.epoch < 0
                or decision.exp > int(time()) + 5 or not record.valid()):
            raise InvalidRouterKey
        grants = CompanyGrants(((scope, record.created_by, decision.epoch),))
        return cls(record, decision.previous, grants, decision.plan), decision.request

    async def current(self, *, mark_used: bool) -> RouterKeyAccess:
        record = self.record
        current = await ApiKeyRecord.router_generation(
            record, previous=self.previous, mark_used=mark_used, projected=self.plan is not None,
        )
        if (current is None or current.key_id != record.key_id or current.revision != record.revision
                or current.created_by != record.created_by or current.company_id != record.company_id
                or current.policy != record.policy or current.valid_until != record.valid_until):
            raise InvalidRouterKey
        return current
