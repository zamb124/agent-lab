"""Changes made through the assistant while the discussion remains open."""

import pytest
from playwright.async_api import Page, expect

from apps.wiki.models.comment import WikiComment
from apps.wiki.models.page import WikiPage
from apps.wiki.models.revision import WikiRevision
from core.types import JsonObject
from tests.ui.e2e.flows_e2e_helpers import open_current_lara_chat
from tests.ui.e2e.lara_e2e_helpers import LaraChat
from tests.ui.e2e.lara_e2e_helpers import chat as chat
from tests.ui.e2e.wiki_e2e_helpers import (
    wiki_api_create_page,
    wiki_e2e_open_page,
    wiki_e2e_tree_row,
)
from tests.ui.e2e_worker import ui_e2e_company_id
from tests.ui.harness import AppUI

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(180),
              pytest.mark.usefixtures("taskiq_worker", "flows_service")]


async def test_lara_wiki_thread_live(chat: LaraChat, wiki_ui: AppUI, auth_token_system: str) -> None:
    company = ui_e2e_company_id()
    page_id = await wiki_api_create_page(
        wiki_ui.origin, auth_token_system, namespace="default", title="Отчёт о доставке", markdown="Сверить накладную.",
    )
    text = "Нужна подпись водителя?"
    pending = "Мой незавершённый ответ"
    skills = ("wiki-platform", "wiki-pages")
    tab = chat.page
    viewer = await tab.context.new_page()
    saved = await tab.context.new_page()

    async def open_panel(page: Page) -> None:
        await wiki_e2e_open_page(page, wiki_ui.origin, page_id)
        await expect(page.locator("wiki-page-view .pm-editor")).to_contain_text("Сверить накладную.")
        if not await page.locator("wiki-page-panel .comment-input").is_visible():
            await page.locator("[data-wiki-panel-comments]").click()
        await expect(page.locator("wiki-page-panel .comment-input")).to_be_visible()

    async def verify(phase: str, *, closed: bool) -> None:
        row = viewer.locator(selector)
        await expect(row).to_have_count(1, timeout=12_000)
        await expect(row.locator(".comment-body")).to_have_text(text)
        await expect(row.locator(".comment-resolved")).to_have_count(int(closed))
        await expect(row).to_have_attribute("data-remote-change", "")
        await expect(row).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
        await expect(row).to_be_in_viewport()
        await expect(draft).to_have_value(pending)
        record = await WikiComment.in_namespace(company, "default", comment_id)
        assert record and (record.resolved_at is not None) == closed and record.body_markdown == text
        _ = await viewer.screenshot(path=chat.folder / f"graph-thread-{phase}.png", animations="disabled")
        await open_panel(saved)
        await expect(saved.locator(selector)).to_contain_text(text)
        await expect(saved.locator(selector + " .comment-resolved")).to_have_count(int(closed))
        assert await saved.locator(selector).get_attribute("data-remote-change") is None
        _ = await saved.screenshot(path=chat.folder / f"graph-thread-{phase}-saved.png", animations="disabled")

    async def previous(name: str) -> None:
        if name == "wiki_create_comment":
            await expect(viewer.locator("[data-wiki-comment]")).to_have_count(0)
        else:
            await expect(viewer.locator(selector + " .comment-body")).to_have_text(text)
            await expect(viewer.locator(selector + " .comment-resolved")).to_have_count(0)
        await expect(draft).to_have_value(pending)

    try:
        await open_panel(viewer)
        draft = viewer.locator("wiki-page-panel .comment-input")
        await draft.fill(pending)
        await wiki_e2e_open_page(tab, wiki_ui.origin, page_id)
        await open_current_lara_chat(tab)
        chat.before_accept = previous
        created = await chat(
            skills, f"Оставь вопрос у этой страницы. {text}", "Вопрос добавлен.",
            wiki_create_comment={"wiki_page_id": page_id, "body_markdown": text},
        )
        comment_id = str(created["wiki_create_comment"]["wiki_comment_id"])
        ref: JsonObject = {"wiki_comment_id": comment_id}
        selector = f'[data-wiki-comment="{comment_id}"]'
        await verify("new", closed=False)
        chat.targets = {name: {"wiki_comment_id": text} for name in ("wiki_resolve_comment", "wiki_delete_comment")}
        _ = await chat(
            skills, "Закрой вопрос про подпись.", "Вопрос решён.",
            wiki_resolve_comment={**ref, "resolved": True},
        )
        await verify("closed", closed=True)
        reopen = viewer.locator(selector + " .resolve-btn")
        await expect(reopen).to_have_text("Открыть снова")
        await reopen.click()
        await verify("reopened", closed=False)
        _ = await chat(skills, "Удали мой вопрос про подпись.", "Вопрос удалён.", wiki_delete_comment=ref)
        await expect(viewer.locator(selector)).to_have_count(0, timeout=12_000)
        await expect(draft).to_have_value(pending)
        assert await WikiComment.in_namespace(company, "default", comment_id) is None
        await open_panel(saved)
        await expect(saved.locator(selector)).to_have_count(0)
        _ = await saved.screenshot(path=chat.folder / "graph-thread-removed.png", animations="disabled")
    finally:
        await saved.close()
        await viewer.close()


async def test_lara_wiki_properties_live(chat: LaraChat, wiki_ui: AppUI, auth_token_system: str) -> None:
    initial, changed = "Доставка в понедельник.", "Доставка в среду."
    key = await wiki_api_create_page(
        wiki_ui.origin, auth_token_system, namespace="default", title="Дата отгрузки", markdown=initial,
    )
    company = ui_e2e_company_id()
    ref: JsonObject = {"wiki_page_id": key}
    page = chat.page
    viewer = await page.context.new_page()
    saved = await page.context.new_page()
    skills = ("wiki-platform", "wiki-pages")
    paper = viewer.locator("wiki-page-view .paper")
    editor = paper.locator(".pm-editor")
    width = viewer.locator("[data-wiki-full-width]")

    async def verify(phase: str, expected: str, *, wide: bool = False) -> None:
        await expect(editor).to_have_text(expected)
        record = await WikiPage.alive_page_in_company(company, key)
        assert record and record.is_full_width == wide and record.text_markdown.strip() == expected
        _ = await viewer.screenshot(path=chat.folder / f"graph-props-{phase}.png", animations="disabled")
        await wiki_e2e_open_page(saved, wiki_ui.origin, key)
        await expect(saved.locator(".pm-editor")).to_have_text(expected)
        await expect(saved.locator(".paper[data-full-width]")).to_have_count(int(wide))
        await expect(saved.locator(".pm-editor [data-remote-change]")).to_have_count(0)
        _ = await saved.screenshot(path=chat.folder / f"graph-props-{phase}-saved.png", animations="disabled")

    async def before(tool: str) -> None:
        if tool == "wiki_update_properties":
            await expect(viewer.locator(".paper[data-full-width]")).to_have_count(0)
        await expect(editor).to_have_text(changed if tool == "wiki_restore_revision" else initial)

    try:
        await viewer.set_viewport_size({"width": 1640, "height": 940})
        for tab in (viewer, page):
            await wiki_e2e_open_page(tab, wiki_ui.origin, key)
            await expect(tab.locator(".pm-editor")).to_have_text(initial)
        await open_current_lara_chat(page)
        chat.before_accept = before
        baseline = await paper.bounding_box()
        assert baseline
        _ = await chat(
            skills, "Разверни текст на всю ширину страницы.", "Страница стала шире.",
            wiki_update_properties={**ref, "is_full_width": True},
        )
        await expect(width).to_have_attribute("data-remote-change", "", timeout=12_000)
        await expect(width).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
        wide = await paper.bounding_box()
        assert wide and wide["width"] > baseline["width"]
        await verify("wide", initial, wide=True)
        await width.click()
        await expect(viewer.locator(".paper[data-full-width]")).to_have_count(0)
        await expect(width).to_be_enabled()
        await verify("narrow", initial)
        _ = await chat(
            skills, "Замени понедельник на среду.", "Дата изменена на среду.",
            wiki_update_markdown={**ref, "markdown": changed, "create_revision": True},
        )
        await expect(editor.locator("[data-remote-change]")).to_have_text(changed, timeout=12_000)
        await verify("edited", changed)
        versions = await WikiRevision.list_for_page_by_created_at_desc(company, "default", key, limit=1)
        assert versions
        chat.targets["wiki_restore_revision"] = {
            "wiki_revision_id": ("Дата отгрузки", f"{versions[0].created_at:%Y-%m-%d %H:%M:%S} UTC"),
        }
        _ = await chat(
            skills, "Восстанови версию до переноса доставки.", "Вернула понедельник.",
            wiki_restore_revision={"wiki_revision_id": versions[0].wiki_revision_id},
        )
        marked = editor.locator("[data-remote-change]")
        await expect(marked).to_have_text(initial, timeout=12_000)
        await expect(marked).to_be_in_viewport()
        await expect(marked).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
        await verify("reverted", initial)
        await viewer.locator("[data-wiki-edited-by]").click()
        panel = viewer.locator("wiki-page-panel")
        await panel.locator("[data-wiki-revision]").first.click()
        await expect(panel.locator(".revision-preview")).to_contain_text(changed)
        await panel.locator("[data-wiki-revision-restore]").click()
        await viewer.locator("platform-confirm-modal .btn-primary").click()
        await verify("returned", changed)
    finally:
        await saved.close()
        await viewer.close()


async def test_lara_wiki_tree_live(chat: LaraChat, wiki_ui: AppUI, auth_token_system: str) -> None:
    company = ui_e2e_company_id()
    skills = ("wiki-platform", "wiki-pages")
    tab = chat.page
    viewer, saved = await tab.context.new_page(), await tab.context.new_page()
    anchor = await wiki_api_create_page(
        wiki_ui.origin, auth_token_system, namespace="default", title="Моя страница", markdown="Продолжаю читать.",
    )
    section, memo = "Отгрузки", "Проверка накладной"
    texts = {section: "Порядок доставки.", memo: "Проверьте подпись."}
    current = viewer.locator("wiki-page-view .pm-editor")
    previous: dict[str, tuple[str, str | None]] = {}

    async def verify_unchanged(tool: str) -> None:
        await expect(current).to_contain_text("Продолжаю читать.")
        if tool in {"wiki_create_page", "wiki_import_markdown"}:
            label = section if tool == "wiki_create_page" else memo
            await expect(viewer.locator("wiki-sidebar platform-tree").get_by_text(label, exact=True)).to_have_count(0)
        for key, (title, parent) in previous.items():
            entry = await WikiPage.alive_page_in_company(company, key)
            assert entry and entry.title == title and entry.parent_page_id == parent
            await expect(wiki_e2e_tree_row(viewer, key)).to_have_attribute("aria-level", "2" if parent else "1")
        if tool == "wiki_restore_page":
            await expect(wiki_e2e_tree_row(viewer, note)).to_have_count(0)
            assert await WikiPage.alive_page_in_company(company, note) is None

    async def verify(key: str, title: str, step: str, parent: str | None = None) -> None:
        row = wiki_e2e_tree_row(viewer, key)
        level = "2" if parent else "1"
        await expect(row).to_have_attribute("aria-level", level, timeout=12_000)
        await expect(row).to_contain_text(title)
        await expect(row).to_have_attribute("data-remote-change", "")
        await expect(row).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
        await expect(row).to_be_in_viewport()
        await expect(current).to_contain_text("Продолжаю читать.")
        await expect(wiki_e2e_tree_row(viewer, anchor)).to_have_attribute("aria-selected", "true")
        _ = await viewer.screenshot(path=chat.folder / f"graph-tree-{step}.png", animations="disabled")
        entry = await WikiPage.alive_page_in_company(company, key)
        assert entry and entry.title == title and entry.parent_page_id == parent and texts[title] in entry.text_markdown
        await wiki_e2e_open_page(saved, wiki_ui.origin, key)
        await expect(saved.locator(".pm-editor")).to_contain_text(texts[title])
        fresh = wiki_e2e_tree_row(saved, key)
        await expect(fresh).to_have_attribute("aria-level", level)
        assert await fresh.get_attribute("data-remote-change") is None
        _ = await saved.screenshot(path=chat.folder / f"graph-tree-{step}-saved.png", animations="disabled")
        previous[key] = (title, parent)

    async def remove(key: str, step: str) -> None:
        title = previous[key][0]
        chat.targets["wiki_delete_page"] = {"wiki_page_id": title}
        _ = await chat(skills, f"Перенеси «{title}» в корзину.", "Страница в корзине.", wiki_delete_page={"wiki_page_id": key})
        await expect(wiki_e2e_tree_row(viewer, key)).to_have_count(0, timeout=12_000)
        await expect(current).to_contain_text("Продолжаю читать.")
        assert await WikiPage.alive_page_in_company(company, key) is None
        await wiki_e2e_open_page(saved, wiki_ui.origin, anchor)
        await expect(wiki_e2e_tree_row(saved, anchor)).to_be_visible()
        await expect(wiki_e2e_tree_row(saved, key)).to_have_count(0)
        _ = await saved.screenshot(path=chat.folder / f"graph-tree-{step}.png", animations="disabled")
        del previous[key]

    try:
        for page in (tab, viewer):
            await wiki_e2e_open_page(page, wiki_ui.origin, anchor)
            await expect(wiki_e2e_tree_row(page, anchor)).to_be_visible()
        await open_current_lara_chat(tab)
        chat.before_accept = verify_unchanged
        result = await chat(
            skills, "Создай раздел «Отгрузки».", "Раздел создан.",
            wiki_create_page={"title": section, "markdown": texts[section]},
        )
        folder = str(result["wiki_create_page"]["wiki_page_id"])
        await verify(folder, section, "created")
        result = await chat(
            skills, "Импортируй памятку о проверке накладной.", "Памятка импортирована.",
            wiki_import_markdown={"markdown": f"---\ntitle: {memo}\n---\n\n{texts[memo]}"},
        )
        note = str(result["wiki_import_markdown"]["wiki_page_id"])
        await verify(note, memo, "imported")
        for parent, prompt, step in ((folder, "Вложи памятку в отгрузки.", "nested"), (None, "Верни памятку в корень.", "root")):
            _ = await chat(
                skills, prompt, "Памятка перемещена.",
                wiki_move_page={"wiki_page_id": note, "parent_page_id": parent, "position": 0},
            )
            await verify(note, memo, step, parent)
        await remove(note, "trashed")
        chat.targets["wiki_restore_page"] = {"wiki_page_id": memo}
        _ = await chat(skills, "Верни памятку из корзины.", "Памятка восстановлена.", wiki_restore_page={"wiki_page_id": note})
        await verify(note, memo, "restored")
        await remove(note, "removed")
        await remove(folder, "empty")
    finally:
        await saved.close()
        await viewer.close()
