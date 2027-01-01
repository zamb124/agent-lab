"""Restore a verified execution actor at both ends of the capability gateway."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from core.capabilities import CapabilityExecutionContext, verify_execution_context
from core.capabilities.models import DelegatedRead
from core.context import reset_context, set_context
from core.context.job_context import build_job_context
from core.identity.membership_revocation import get_membership_revocation_registry
from core.models.context_models import Context
from core.models.identity_models import Company, User, UserStatus


async def check_membership_revocation(user_id: str, company_id: str) -> None:
    if await get_membership_revocation_registry().is_revoked(user_id, company_id):
        raise PermissionError("Company membership revoked")


@asynccontextmanager
async def capability_context(execution: CapabilityExecutionContext | DelegatedRead) -> AsyncGenerator[Context, None]:
    """The caller verifies the signature. Never reuse a saved roster or a caller's JWT."""
    if execution.user_id is None:
        raise PermissionError("Capability context requires user_id")
    user = await User.get(execution.user_id)
    company = await Company.get(execution.company_id)
    if user is None or company is None:
        raise PermissionError("Capability actor is unavailable")
    await check_membership_revocation(user.user_id, company.company_id)
    if (isinstance(execution, CapabilityExecutionContext) and execution.public_embed_session_id is not None
            and verify_execution_context(execution).is_search_attachment_reader):
        if user.status != UserStatus.ACTIVE:
            raise PermissionError("Public visitor is unavailable")
        user = user.as_public_visitor(company.company_id)
    elif company.company_id not in user.companies and user.user_id not in company.members:
        raise PermissionError("Company membership required")
    if isinstance(execution, DelegatedRead):
        context = build_job_context(
            company=company, user=user, host=urlsplit(execution.issuer).netloc,
            trace_id=execution.trace_id, session_id=execution.request_id, channel="mcp",
        )
        updates: dict[str, object] = {"auth_token": None}
    else:
        trace_id = execution.trace_id or (execution.request_id or "").strip() or f"capability:{execution.session_id}"
        context = build_job_context(
            company=company, user=user, host="",
            trace_id=trace_id, session_id=execution.session_id, channel=execution.channel,
        )
        updates = {"flow_id": execution.flow_id}
    if execution.namespace is not None:
        updates["active_namespace"] = execution.namespace
    active = context.model_copy(update=updates)
    token = set_context(active)
    try:
        yield active
    finally:
        reset_context(token)
