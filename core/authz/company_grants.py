"""Keep a successful OpenFGA Check valid until a shared transaction commits."""

from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from itertools import chain

from core.authz.errors import AuthzDenied, AuthzUnavailable
from core.authz.models import AuthzObject, AuthzSubject, AuthzTuple
from core.authz.types import AuthzObjectType, AuthzRelation
from core.models.company_grant_epoch import CompanyGrantEpoch, GrantUpdatePending

# All direct inputs to company.can_admin and company.can_view in model.fga.
_RELATIONS = frozenset({AuthzRelation.ADMIN, AuthzRelation.OWNER, AuthzRelation.MEMBER})


def company_grant_scope(company: AuthzObject, subject: AuthzSubject) -> str:
    return f"{company.fga_id}#{subject.fga_user}"


@dataclass(frozen=True, slots=True)
class CompanyGrants:
    """Version witnesses only. Authorization remains exclusively in OpenFGA."""

    versions: tuple[tuple[str, str, int], ...]

    async def lock(self) -> None:
        """Inside admission, before the company lock. No network calls."""
        await self._validate(lock=True)

    async def verify(self) -> None:
        """At the return boundary for a read-only request."""
        await self._validate(lock=False)

    async def _validate(self, *, lock: bool) -> None:
        for scope, user_id, revision in self.versions:
            if not await CompanyGrantEpoch.unchanged(scope, user_id, revision, lock=lock):
                raise AuthzDenied("Company permissions changed during authorization")


async def snapshot(company: AuthzObject, user_id: str) -> tuple[str, str, int]:
    scope = company_grant_scope(company, AuthzSubject.user(user_id))
    try:
        revision = await CompanyGrantEpoch.active_revision(scope, user_id)
    except GrantUpdatePending as exc:
        raise AuthzUnavailable("Company permission update pending") from exc
    if revision is None:
        raise AuthzDenied("No active company principal")
    return scope, user_id, revision


@asynccontextmanager
async def changing_grants(
    writes: Sequence[AuthzTuple], deletes: Sequence[AuthzTuple]
) -> AsyncGenerator[bool]:
    """Report whether the caller must rule out ambiguous retries."""
    scopes = {
        company_grant_scope(item.obj, item.subject)
        for item in chain(writes, deletes)
        if item.obj.object_type is AuthzObjectType.COMPANY and item.relation in _RELATIONS
    }
    if not scopes:
        yield False
        return
    try:
        await CompanyGrantEpoch.begin_changes(scopes)
    except RuntimeError as exc:
        raise AuthzUnavailable("Cannot start company permission update") from exc
    confirmed = False
    try:
        yield True
        confirmed = True
    finally:
        try:
            await CompanyGrantEpoch.end_changes(scopes, confirmed=confirmed)
        except RuntimeError as exc:
            raise AuthzUnavailable("Cannot publish company permission update") from exc
