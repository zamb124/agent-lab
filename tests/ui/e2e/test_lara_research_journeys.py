"""Public search, skill resources and chat cards from the Lara drawer."""

import pytest
from httpx2 import AsyncClient
from playwright.async_api import Page, expect

from core.clients.pravo import PravoClient
from core.clients.rag_client import RagClient
from core.clients.service_client import ServiceClient
from core.types import JsonObject, require_json_object
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.fixtures.office_files import download_flow_file
from tests.flows.agent_skills_harness import text_response, tool_rows
from tests.networkle.analysis_helpers import note_analysis_responses
from tests.ui.e2e.lara_e2e_helpers import LARA_CHAT, LaraChat, journal_today
from tests.ui.e2e.lara_e2e_helpers import chat as chat
from tests.ui.e2e.lara_e2e_helpers import open_journal as open_journal

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(200),
              pytest.mark.usefixtures("taskiq_worker", "flows_service")]

_WEB = ("platform-workspace", "web-research")


async def test_lara_reference(chat: LaraChat) -> None:
    result = await chat(
        ("platform-workspace", "document-workspace"), "Проверь по справке, умеешь ли ты создавать файлы.",
        "В справке есть инструмент для создания файла.",
        read_agent_skill_reference={"agent_skill_id": "document-workspace", "original_name": "document-workspace-reference.md"},
    )
    assert "create_file" in str(result["read_agent_skill_reference"]["content"])
    turn = chat.page.locator(f"{LARA_CHAT} article.task").last
    await expect(turn.locator('.fu-chip[data-kind="skill"][data-status="done"]')).to_have_count(2)


async def test_lara_card(chat: LaraChat) -> None:
    title = "Резерв склада"
    result = await chat(
        ("flows-platform", "flows-editor", "conversation-cards"), "Покажи в диалоге карточку резерва склада.",
        "Вывела карточку в этом диалоге.",
        ui_render={"slot_id": "conversation", "blocks": [{"type": "text", "block_id": "stock", "markdown": title}]},
    )
    assert result["ui_render"]["block_ids"] == ["stock"]
    await expect(chat.page.locator(LARA_CHAT).get_by_text(title, exact=True)).to_be_visible()


@pytest.mark.network
async def test_lara_web_read(
    chat: LaraChat, flows_client_http: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    args: JsonObject = {"url": "https://linnex.io/blog/ai-agent-code", "max_markdown_chars": 50_000}
    result = await chat(
        _WEB, "Сохрани снимок статьи о коде агента и проверь текст.", "Снимок готов. В статье есть пример на Python.",
        browser_page_markdown=args, browser_page_snapshot=args,
    )
    await expect(chat.page.locator(f"{LARA_CHAT} .fu-preview")).to_have_count(0)
    for name, field in (("browser_page_markdown", "markdown"), ("browser_page_snapshot", "text")):
        content = result[name][field]
        assert isinstance(content, str) and "Sandbox" in content and "Python" in content
    file_id = result["browser_page_snapshot"]["file_id"]
    assert isinstance(file_id, str)
    saved = await download_flow_file(flows_client_http, auth_headers_system, file_id)
    assert b"Sandbox" in saved and b"Python" in saved


@pytest.mark.network
async def test_lara_web_search(chat: LaraChat) -> None:
    result = await chat(
        _WEB, "Найди документацию Python, затем выполни поиск сразу для Python и Go.",
        "Нашла ссылки в обоих поисках.",
        browser_duckduckgo_links={"query": "Python documentation", "per_query_limit": 2},
        browser_duckduckgo_links_batch={"queries": ["Python documentation", "Go documentation"], "per_query_limit": 2},
    )
    await expect(chat.page.locator(f"{LARA_CHAT} .fu-preview")).to_have_count(0)
    for listing in result.values():
        urls = listing["urls"]
        assert isinstance(urls, list) and urls and all(str(url).startswith(("https://", "http://")) for url in urls)


@pytest.mark.network
async def test_lara_catalog_search(chat: LaraChat, unique_id: str, auth_headers_system: dict[str, str]) -> None:
    namespace = f"ips_{unique_id}"
    skills = ("business-services", "regional-sources", "documents-platform", "knowledge-rag")
    catalog = await chat(
        skills, "Найди документы об образовании в правовом каталоге и подготовь индекс.",
        "Подготовила индекс для поиска по документу.",
        pravo_catalog_search={"keyword": "образование", "page": 1},
        rag_create_namespace={"name": namespace, "description": "Поиск по документу"},
    )
    act = tool_rows(catalog["pravo_catalog_search"]["items"])[0]
    assert act["title"] and act["document_hash"]
    # Search a fixed reference from the service integration suite, independent of catalogue ranking.
    digest = "007c57b8a5c11e0eb8e77ae8e75586909c5a0e5fb9ab0d295b8acc3344ac4ccf"
    result = await chat(
        skills, "Загрузи указанный акт по идентификатору и найди в нём статьи.", "Нашла фрагмент документа.",
        pravo_document_rag_search={"namespace_id": namespace, "collection_id": "acts", "document_ref": digest,
                                   "query": "статья", "limit": 3},
    )
    found = result["pravo_document_rag_search"]
    assert found["document_ingested"] is True and found["pravo_document_hash"] == digest
    document = tool_rows(found["documents"])[0]
    doc_id = PravoClient.rag_document_id(digest)
    assert document["rag_document_id"] == doc_id and document["indexed_into_rag_this_call"] is True
    with service_client_asgi_auth_context(auth_headers_system):
        actual = await RagClient(ServiceClient()).get_namespace_document_content(namespace, doc_id)
    assert actual.document_id == doc_id and actual.chunks_count > 0
    hits = tool_rows(found["results"])
    assert any(
        isinstance(hit["content"], str) and len(hit["content"]) > 80
        and hit["content"] not in actual.document_name and hit["content"] in actual.markdown
        for hit in hits
    )


async def test_lara_analysis(chat: LaraChat, unique_id: str, open_journal: Page) -> None:
    skills = ("networkle", "networkle-notes", "networkle-entities")
    title = f"Встреча {unique_id}"
    contact = f"Иван {unique_id}"

    async def verify(step: str, state: str) -> None:
        for saved in (False, True):
            if saved:
                _ = await open_journal.reload()
            await expect(card).to_contain_text(contact, timeout=12_000)
            await expect(card.locator(f".analyze-btn{state}")).to_be_visible(timeout=12_000)
            if saved:
                await expect(card).not_to_have_attribute("data-remote-change", "")
            else:
                await expect(card).to_have_attribute("data-remote-change", "")
                await expect(card).to_be_in_viewport()
            suffix = "-saved" if saved else ""
            _ = await open_journal.screenshot(path=chat.folder / f"graph-entities-{step}{suffix}.png", animations="disabled")

    model = text_response(note_analysis_responses(title, contact)[0]["content"])
    created = await chat(
        skills, "Создай заметку о встрече и подготовь список участников.", "Нашла участника встречи.", (model,),
        networkle_create_note_and_analyze={"name": title, "description": f"Участвовал {contact}.",
                                           "note_date": await journal_today(open_journal)},
    )
    note = created["networkle_create_note_and_analyze"]
    button = open_journal.locator(f'button[data-note-id="{note["entity_id"]}"]')
    card = open_journal.locator(".note-card").filter(has=button)
    assert contact in str(require_json_object(note["analyze"])["entities"])
    await verify("draft", ".has-draft")
    key: JsonObject = {"note_id": note["entity_id"]}
    ref: JsonObject = {"entity_id": note["entity_id"]}
    chat.targets = {
        name: {"note_id": title}
        for name in ("networkle_discard_analysis_draft", "networkle_analyze_note_text", "networkle_apply_analysis_draft")
    }
    declined = await chat(
        skills, "Отклони предложенный разбор и проверь заметку.", "Черновик разбора удалён.",
        networkle_discard_analysis_draft=key, networkle_get_entity=ref,
    )
    assert declined["networkle_discard_analysis_draft"]["status"] == "draft_discarded"
    assert "ai_analysis_draft" not in str(declined["networkle_get_entity"]["entity"])
    await verify("discard", ":not(.has-draft):not(.has-applied):not(.analysis-failed)")
    for step in ("analyze", "repeated-analysis"):
        if step == "repeated-analysis":
            discarded = await chat(
                skills, "Отмени повторный разбор, оставь текст заметки.", "Разбор удалён, текст остался.",
                networkle_discard_analysis_draft=key, networkle_get_entity=ref,
            )
            previous = require_json_object(discarded["networkle_get_entity"]["entity"])
            assert contact in str(previous) and "ai_analysis_draft" not in str(previous)
            await verify("analysis-removed", ":not(.has-draft):not(.has-applied):not(.analysis-failed)")
        analysis = await chat(
            skills, "Проанализируй текст заметки заново.", "Повторный разбор готов.", (model,),
            networkle_analyze_note_text=key,
        )
        assert contact in str(analysis["networkle_analyze_note_text"]["analyze"])
        await verify(step, ".has-draft")
    preview = await chat(
        skills, "Покажи черновик до сохранения.", "В заметке есть черновик разбора.",
        networkle_get_entity=ref,
    )
    entity = str(preview["networkle_get_entity"]["entity"])
    assert "ai_analysis_draft" in entity and contact in entity and "ai_analysis_applied_at" not in entity
    applied = await chat(
        skills, "Подтверждаю разбор. Сверь изменения.", "Разбор применён.",
        networkle_apply_analysis_draft=key, networkle_get_entity=ref,
    )
    assert applied["networkle_apply_analysis_draft"]["mode"] == "apply"
    assert "ai_analysis_applied_at" in str(applied["networkle_get_entity"]["entity"])
    await verify("applied", ".has-applied")
