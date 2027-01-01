"""Кто просит байты. Флагов нет: каждый вызывающий — свой тип."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from core.models.context_models import Context


@dataclass(frozen=True, slots=True)
class SessionPrincipal:
    user_id: str
    company_id: str
    public_embed_session_id: str | None = None

    @classmethod
    def from_context(cls, context: Context, company_id: str) -> Self:
        scope = context.visitor_scope
        return cls(
            user_id=context.user.user_id, company_id=company_id,
            public_embed_session_id=scope.session_id if scope is not None else None,
        )


@dataclass(frozen=True, slots=True)
class ExecutionPrincipal:
    company_id: str
    flow_id: str
    user_id: str | None = None
    session_id: str | None = None
    public_embed_session_id: str | None = None


@dataclass(frozen=True, slots=True)
class SystemPrincipal:
    company_id: str


@dataclass(frozen=True, slots=True)
class SignedFileGrant:
    file_id: str
    company_id: str


@dataclass(frozen=True, slots=True)
class AnonymousPrincipal:
    pass


FilePrincipal = (
    SessionPrincipal | ExecutionPrincipal | SystemPrincipal | SignedFileGrant | AnonymousPrincipal
)


def principal_company_id(principal: FilePrincipal) -> str | None:
    if isinstance(principal, AnonymousPrincipal):
        return None
    return principal.company_id
