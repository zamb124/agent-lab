"""Страница бейджей компании: порядок created_at и фильтр сотрудника."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from core.models.identity_models import UserBadge


async def test_badge_page_is_newest_first_and_filters_user(unique_id: str) -> None:
    """Вторая страница старше первой; фильтр user_id не отдаёт чужой бейдж."""
    company_id = f"co_{unique_id}"
    older = UserBadge(
        badge_id=f"old_{unique_id}",
        company_id=company_id,
        code=f"code-old-{unique_id}",
        user_id=f"user_a_{unique_id}",
        created_at=datetime.now(UTC) - timedelta(hours=2),
    )
    newer = UserBadge(
        badge_id=f"new_{unique_id}",
        company_id=company_id,
        code=f"code-new-{unique_id}",
        user_id=f"user_b_{unique_id}",
        created_at=datetime.now(UTC) - timedelta(hours=1),
    )
    try:
        _ = await UserBadge.objects.create(instance=older)
        _ = await UserBadge.objects.create(instance=newer)
        first = await UserBadge.page_for_company_by_created_at_desc(
            company_id, user_id=None, limit=1, offset=0
        )
        second = await UserBadge.page_for_company_by_created_at_desc(
            company_id, user_id=None, limit=1, offset=1
        )
        assert first.total == 2
        assert [item.badge_id for item in first.items] == [newer.badge_id]
        assert [item.badge_id for item in second.items] == [older.badge_id]
        only_a = await UserBadge.page_for_company_by_created_at_desc(
            company_id, user_id=older.user_id, limit=10, offset=0
        )
        assert only_a.total == 1
        assert [item.code for item in only_a.items] == [older.code]
        await UserBadge.delete_by_badge_id(newer.badge_id)
        after_delete = await UserBadge.page_for_company_by_created_at_desc(
            company_id, user_id=None, limit=10, offset=0
        )
        assert after_delete.total == 1
        assert [item.badge_id for item in after_delete.items] == [older.badge_id]
        with pytest.raises(ValueError, match="company_id is required"):
            _ = await UserBadge.page_for_company_by_created_at_desc(
                "", user_id=None, limit=10, offset=0
            )
    finally:
        await UserBadge.delete_by_badge_id(older.badge_id)
        await UserBadge.delete_by_badge_id(newer.badge_id)
