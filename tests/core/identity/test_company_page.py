"""Окно компаний: system первая, остальные по имени, total совпадает с числом строк."""

from __future__ import annotations

import pytest

from core.models.identity_models import Company
from core.models.identity_models.contracts import SYSTEM_COMPANY_ID


async def test_company_page_pins_system_and_counts_every_row(unique_id: str) -> None:
    """Новая компания увеличивает total на один и встречается в окне ровно один раз."""
    earlier_id = f"co-page-a-{unique_id}"
    later_id = f"co-page-b-{unique_id}"
    created = [
        Company(
            company_id=earlier_id,
            name=f"!page-a-{unique_id}",
            subdomain=f"page-a-{unique_id}",
        ),
        Company(
            company_id=later_id,
            name=f"!page-b-{unique_id}",
            subdomain=f"page-b-{unique_id}",
        ),
    ]
    try:
        before = await Company.page_named_after_system_by_name_and_company_id_asc(
            limit=1, offset=0
        )
        assert [row.company_id for row in before.items] == [SYSTEM_COMPANY_ID]
        assert before.total >= 1
        assert before.limit == 1
        assert before.offset == 0
        for company in created:
            _ = await Company.set(company)
        first = await Company.page_named_after_system_by_name_and_company_id_asc(
            limit=1, offset=0
        )
        assert first.total == before.total + 2
        seen: list[str] = []
        offset = 0
        while offset < first.total:
            page = await Company.page_named_after_system_by_name_and_company_id_asc(
                limit=50, offset=offset
            )
            assert page.total == first.total
            assert len(page.items) == min(50, first.total - offset)
            seen.extend(row.company_id for row in page.items)
            offset += len(page.items)
        assert seen[0] == SYSTEM_COMPANY_ID
        assert seen.count(SYSTEM_COMPANY_ID) == 1
        assert seen.count(earlier_id) == 1
        assert seen.count(later_id) == 1
        assert seen.index(earlier_id) < seen.index(later_id)
        empty = await Company.page_named_after_system_by_name_and_company_id_asc(
            limit=1, offset=first.total
        )
        assert empty.items == []
        assert empty.total == first.total
        with pytest.raises(ValueError, match="limit must be >= 1"):
            _ = await Company.page_named_after_system_by_name_and_company_id_asc(
                limit=0, offset=0
            )
    finally:
        _ = await Company.objects.filter(company_id=earlier_id).delete()
        _ = await Company.objects.filter(company_id=later_id).delete()
