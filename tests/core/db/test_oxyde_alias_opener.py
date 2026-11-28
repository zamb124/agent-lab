"""Ленивый алиас открывается до пула. Неизвестный алиас падает нашей ошибкой."""

from __future__ import annotations

import pytest
from oxyde import execute_raw

import core.db.oxyde_runtime  # noqa: F401  # ставит открытие алиаса до запросов


async def test_unknown_alias_raises_before_pool_lookup() -> None:
    """execute_raw не доходит до KeyError реестра, если URL алиаса не задан."""
    _ = core.db.oxyde_runtime
    with pytest.raises(RuntimeError, match="database alias missing-alias has no URL"):
        _ = await execute_raw("SELECT 1 AS c", [], using="missing-alias")


async def test_shared_select_still_returns_a_row() -> None:
    """Уже открытый shared отвечает строкой, обёртка его не перехватывает."""
    rows = await execute_raw("SELECT 1 AS c", [], using="shared")
    assert rows == [{"c": 1}]
