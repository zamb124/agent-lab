"""HTTP API публикации проектов."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from apps.sandbox.di import Di
from apps.sandbox.guest.services.identity import guest_identity_scope
from core.errors.boundary import PlatformAccessDeniedError
from core.models.identity_models import Company, User
from core.sandbox.guest.models import (
    GuestRebuildRequest,
    GuestRebuildResponse,
    SandboxGuestLogsResponse,
    SandboxGuestStatusResponse,
)
from core.websocket import raise_invalid

router = APIRouter(tags=["sandbox-guest"])


async def _load_identity(
    *, user_id: str, company_id: str
) -> tuple[User, Company]:
    user = await User.get(user_id)
    if user is None:
        raise PlatformAccessDeniedError(
            f"user not found: {user_id}",
            error_code="user_not_found",
            error_params={"user_id": user_id},
        )
    company = await Company.get(company_id)
    if company is None:
        raise PlatformAccessDeniedError(
            f"company not found: {company_id}",
            error_code="company_not_found",
            error_params={"company_id": company_id},
        )
    return user, company


@router.post("/rebuild", response_model=GuestRebuildResponse)
async def rebuild_guest_image(
    body: GuestRebuildRequest,
    di: Di,
) -> GuestRebuildResponse:
    user, company = await _load_identity(
        user_id=body.user_id, company_id=body.company_id
    )
    async with guest_identity_scope(user=user, company=company):
        try:
            return await di.project_service.rebuild(body)
        except ValueError as exc:
            raise_invalid(exc)


@router.get("/runtimes/{flow_id}/{node_id}", response_model=SandboxGuestStatusResponse)
async def sandbox_guest_status(
    flow_id: str,
    node_id: str,
    di: Di,
) -> SandboxGuestStatusResponse:
    try:
        return await di.project_service.status(flow_id, node_id)
    except ValueError as exc:
        raise_invalid(exc)


@router.get("/runtimes/{flow_id}/{node_id}/logs", response_model=SandboxGuestLogsResponse)
async def sandbox_guest_logs(
    flow_id: str,
    node_id: str,
    di: Di,
    task_id: Annotated[str | None, Query()] = None,
    session_id: Annotated[str | None, Query()] = None,
    context_id: Annotated[str | None, Query()] = None,
) -> SandboxGuestLogsResponse:
    try:
        return await di.project_service.logs(
            flow_id,
            node_id,
            task_id=task_id,
            session_id=session_id,
            context_id=context_id,
        )
    except ValueError as exc:
        raise_invalid(exc)


@router.delete("/runtimes/{flow_id}/{node_id}", status_code=204)
async def drop_sandbox_guest(
    flow_id: str,
    node_id: str,
    di: Di,
) -> None:
    try:
        await di.project_service.drop_runtime(flow_id, node_id)
    except ValueError as exc:
        raise_invalid(exc)
