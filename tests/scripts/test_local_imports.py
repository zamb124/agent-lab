"""Проверки гейта scripts/gates/backend/local_imports.py."""

from __future__ import annotations

from scripts.gates.backend.local_imports import local_import_errors


def test_function_level_import_is_reported_once() -> None:
    """Импорт в функции — нарушение; во вложенной функции считается один раз; уровень файла и TYPE_CHECKING — нет."""
    source = (
        "from typing import TYPE_CHECKING\n"
        "import math\n"
        "if TYPE_CHECKING:\n"
        "    from PIL import Image\n"
        "def outer():\n"
        "    def body():\n"
        "        from apps.stock.models.wave import StockWave\n"
        "        return StockWave\n"
        "    return body\n"
        "async def load():\n"
        "    import json\n"
        "    return json\n"
    )
    errors = local_import_errors("apps/x/sample.py", source)
    assert errors == [
        "apps/x/sample.py:7: локальный импорт apps.stock.models.wave в outer()",
        "apps/x/sample.py:11: локальный импорт json в load()",
    ]
