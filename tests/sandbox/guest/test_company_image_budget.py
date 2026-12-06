from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timezone

import pytest

from core.sandbox.guest.models import (
    GuestBuildStatus,
    GuestInvokeKind,
    GuestLanguage,
    SandboxGuest,
    sandbox_guest_id,
)


@pytest.fixture
async def sandbox_guest_record_ids(
    sandbox_guest_di,
) -> AsyncIterator[list[str]]:
    _ = sandbox_guest_di
    ids: list[str] = []
    yield ids
    for runtime_id in ids:
        deleted = await SandboxGuest.delete_by_id(runtime_id)
        _ = deleted


@pytest.mark.asyncio
async def test_company_image_budget_exceeded(
    sandbox_guest_di,
    sandbox_guest_record_ids: list[str],
    unique_id: str,
) -> None:
    company_id = f"co_guest_budget_{unique_id}"
    flow_id = f"flow_budget_{unique_id}"
    node_id = "agent"
    runtime_id = sandbox_guest_id(flow_id, node_id)
    budget = sandbox_guest_di.farm_service.farm_config.company_image_budget_bytes
    runtime = SandboxGuest(
        sandbox_guest_id=runtime_id,
        flow_id=flow_id,
        node_id=node_id,
        company_id=company_id,
        catalog_id=f"cat_budget_{unique_id}",
        language=GuestLanguage.PYTHON,
        invoke_kind=GuestInvokeKind.CLI,
        invoke_argv=["python", "main.py"],
        image_digest=f"inprocess:old-{unique_id}",
        image_bytes=budget,
        build_status=GuestBuildStatus.READY,
        updated_at=datetime.now(timezone.utc),
    )
    saved = await SandboxGuest.set(runtime)
    assert saved is True
    sandbox_guest_record_ids.append(runtime_id)
    with pytest.raises(ValueError, match="company image budget"):
        await sandbox_guest_di.farm_service._assert_company_budget(
            company_id,
            1,
            f"inprocess:new-{unique_id}",
        )
