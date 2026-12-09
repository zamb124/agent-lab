# -*- coding: utf-8 -*-
"""Кадры статьи «Документ, который правят и человек, и агент» (blog/ai-agent-documents).

Прогон: uv run pytest tests/ui/shots/test_blog_agent_documents_shots.py -q -s
Выход: out/blog/ai-agent-documents/<frame>.png → scripts/tools/blog_shots_optimize.py.
"""

import pytest
from playwright.async_api import Page

from tests.ui.shots.seed_content import api_origin

pytestmark = pytest.mark.asyncio

BLOG_SLUG = "ai-agent-documents"


async def _goto(page: Page, url: str, settle_ms: int) -> None:
    await page.goto(url, wait_until="networkidle")
    await page.wait_for_timeout(settle_ms)


async def test_shot_cover(
    shot_desktop_page: Page, marketing_seeded, save_blog_shot
) -> None:
    """Обложка: презентация в редакторе OnlyOffice — цветные слайды читаются в hero."""
    file_ids = marketing_seeded["office"]["file_ids"]
    assert len(file_ids) >= 3, "office: в сиде меньше трёх файлов"
    await _goto(
        shot_desktop_page,
        f"{api_origin('office')}/documents/edit/{file_ids[2]}",
        settle_ms=9000,
    )
    await save_blog_shot(shot_desktop_page, BLOG_SLUG, "cover")


async def test_shot_documents_explorer(
    shot_desktop_page: Page, marketing_seeded, save_blog_shot
) -> None:
    """Проводник: дерево каталогов и файлы разных типов рядом."""
    catalog_id = str(marketing_seeded["office"]["catalog_id"])
    await _goto(
        shot_desktop_page,
        f"{api_origin('office')}/documents/?catalog_id={catalog_id}",
        settle_ms=3500,
    )
    await save_blog_shot(shot_desktop_page, BLOG_SLUG, "documents-explorer")


async def test_shot_documents_editor(
    shot_desktop_page: Page, marketing_seeded, save_blog_shot
) -> None:
    """Справочник сотрудника (docx) в редакторе: живое состояние OnlyOffice."""
    file_ids = marketing_seeded["office"]["file_ids"]
    await _goto(
        shot_desktop_page,
        f"{api_origin('office')}/documents/edit/{file_ids[0]}",
        settle_ms=9000,
    )
    await save_blog_shot(shot_desktop_page, BLOG_SLUG, "documents-editor")


async def test_shot_documents_spreadsheet(
    shot_desktop_page: Page, marketing_seeded, save_blog_shot
) -> None:
    """Сегментный анализ (xlsx): ячейки, которые агент правит через update_cells."""
    file_ids = marketing_seeded["office"]["file_ids"]
    await _goto(
        shot_desktop_page,
        f"{api_origin('office')}/documents/edit/{file_ids[1]}",
        settle_ms=9000,
    )
    await save_blog_shot(shot_desktop_page, BLOG_SLUG, "documents-spreadsheet")
