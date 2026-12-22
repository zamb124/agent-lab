"""Страница заявок компании: статус и порядок created_at."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from apps.networkle.models.access_request import AccessRequest


def _request(
    *,
    access_request_id: str,
    company_id: str,
    status: str,
    created_at: datetime,
) -> AccessRequest:
    return AccessRequest(
        access_request_id=access_request_id,
        company_id=company_id,
        requester_id=f"req-{company_id}",
        requester_company_id=company_id,
        owner_id=f"own-{company_id}",
        resource_type="entity",
        resource_id=f"ent-{access_request_id}",
        created_at=created_at,
        updated_at=created_at,
        status=status,
    )


async def test_access_request_page_filters_status_and_orders_newest_first(
    unique_id: str,
) -> None:
    """Фильтр pending не отдаёт approved. Пустой status отдаёт обе, новая первая."""
    company_id = f"arpage-{unique_id}"
    now = datetime.now(UTC)
    pending = _request(
        access_request_id=f"pending-{unique_id}",
        company_id=company_id,
        status="pending",
        created_at=now - timedelta(hours=2),
    )
    approved = _request(
        access_request_id=f"approved-{unique_id}",
        company_id=company_id,
        status="approved",
        created_at=now - timedelta(hours=1),
    )
    rows = [pending, approved]
    try:
        for row in rows:
            _ = await AccessRequest.create(row)
        only_pending = await AccessRequest.list_by_status_created_at_desc(
            company_id, "pending", limit=10, offset=0
        )
        assert [row.access_request_id for row in only_pending] == [pending.access_request_id]
        assert await AccessRequest.count_by_status(company_id, "pending") == 1
        both = await AccessRequest.list_by_status_created_at_desc(
            company_id, "", limit=10, offset=0
        )
        assert [row.access_request_id for row in both] == [
            approved.access_request_id,
            pending.access_request_id,
        ]
        assert await AccessRequest.count_by_status(company_id, None) == 2
        with pytest.raises(ValueError, match="offset must be >= 0"):
            _ = await AccessRequest.list_by_status_created_at_desc(
                company_id, None, limit=1, offset=-1
            )
    finally:
        for row in rows:
            _ = await AccessRequest.objects.filter(
                access_request_id=row.access_request_id
            ).delete()
