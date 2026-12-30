"""Новая компания получает редактируемое дерево, повторная доставка бережёт изменения."""

import asyncio

import pytest
from httpx2 import AsyncClient

from apps.frontend.realtime.companies_operations import CompanyCreated
from apps.wiki.backfill import backfill_company
from apps.wiki.content.starter import starter_page_id
from apps.wiki.di import WikiDi
from apps.wiki.models.api import WikiPageResponse, WikiTreeResponse
from apps.wiki.models.domain import WikiBacklink
from apps.wiki.models.page import WikiPage
from core.authz.models import AuthzObject
from core.clients.service_client import ServiceClientError
from core.context import get_context
from core.models.i18n_models import Language
from core.models.identity_models import Company
from core.pagination import ListResponse
from core.utils.tokens import get_token_service
from tests.fixtures.agreements import workspace_request
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.wiki.conftest import API_PREFIX, NAMESPACE_HEADER, PAGES_URL

_INIT = f"{API_PREFIX}/internal/company/init"
_DEFAULT = {NAMESPACE_HEADER: "default"}


@pytest.mark.real_taskiq
async def test_company_creation_seeds_wiki_via_idle(
    frontend_client: AsyncClient,
    auth_headers: dict[str, str],
    unique_id: str,
) -> None:
    """Проверяем всю цепочку от регистрации компании до страниц в её общем пространстве."""
    name = f"Beacon {unique_id}"
    response = await frontend_client.post(
        "/frontend/api/companies",
        json=await workspace_request(frontend_client, {**auth_headers, "Accept-Language": "en"}, name, f"beacon-{unique_id}"[:48]),
        headers={**auth_headers, "Accept-Language": "en"},
    )
    assert response.status_code == 200, response.text
    company_id = CompanyCreated.model_validate_json(response.content).company_id
    async with asyncio.timeout(50):
        while True:
            company = await Company.get(company_id)
            assert company is not None
            status = company.metadata["initialization_status"]
            if status in {"completed", "failed"}:
                break
            await asyncio.sleep(0.3)
    assert status == "completed", company.metadata.get("initialization_error")
    tree = await WikiPage.list_alive_summaries_by_depth_position_and_title_asc(company_id, "default")
    assert [page.title for page in tree] == [
        f"Welcome to {name}", "Your first week", "Project brief · Beacon", "Meeting notes · Pilot launch"
    ]
    assert {page.last_edited_by_user_id for page in tree} == {company.owner_user_id}


async def test_company_init_preserves_edits_trash_and_links(
    wiki_client_anonymous: AsyncClient,
    auth_headers: dict[str, str],
    auth_token: str,
    unique_id: str,
) -> None:
    """Параллельные команды дают одно дерево. Повтор не затирает контент и корзину."""
    client = wiki_client_anonymous
    claims = get_token_service().validate_token(auth_token)
    assert claims is not None
    headers = {**auth_headers, **_DEFAULT}
    body = {"company_id": claims.company_id, "language": "ru"}
    replies = await asyncio.gather(*(client.post(_INIT, headers=headers, json=body) for _ in range(2)))
    assert [reply.status_code for reply in replies] == [204, 204], [reply.text for reply in replies]
    tree = await client.get(PAGES_URL, headers=headers)
    assert tree.status_code == 200, tree.text
    root, team, project, notes = WikiTreeResponse.model_validate_json(tree.content).items
    root_id = root.wiki_page_id
    assert root.is_start_page is True
    assert root.has_children is True
    assert [row.parent_page_id for row in [team, project, notes]] == [root_id] * 3
    assert [row.title for row in [team, project, notes]] == [
        "Первая неделя в команде", "Паспорт проекта «Маяк»", "Итоги встречи по запуску",
    ]
    page = await client.get(f"{PAGES_URL}/{root_id}", headers=headers)
    assert page.status_code == 200, page.text
    detail = WikiPageResponse.model_validate_json(page.content)
    assert detail.can_edit is True
    assert detail.page.link_enabled is False
    backlinks = await client.get(
        f"{API_PREFIX}/backlinks", headers=headers,
        params={"target_kind": "wiki_page", "target_id": project.wiki_page_id},
    )
    assert backlinks.status_code == 200, backlinks.text
    assert {row.wiki_page_id for row in ListResponse[WikiBacklink].model_validate_json(backlinks.content).items} == {
        root_id, team.wiki_page_id, notes.wiki_page_id,
    }
    title = f"Справочник {unique_id}"
    saved = await client.put(
        f"{PAGES_URL}/{root_id}/content", headers=headers, json={"title": title, "markdown": "Наш текст"}
    )
    assert saved.status_code == 200, saved.text
    deleted = await client.delete(f"{PAGES_URL}/{notes.wiki_page_id}", headers=headers)
    assert deleted.status_code == 204, deleted.text
    retry = await client.post(_INIT, headers=headers, json=body)
    assert retry.status_code == 204, retry.text
    current = await client.get(PAGES_URL, headers=headers)
    assert [row.wiki_page_id for row in WikiTreeResponse.model_validate_json(current.content).items] == [
        root_id, team.wiki_page_id, project.wiki_page_id,
    ]
    response = await client.get(f"{PAGES_URL}/{root_id}", headers=headers)
    edited = WikiPageResponse.model_validate_json(response.content).page
    assert (edited.title, edited.text_markdown) == (title, "Наш текст")


async def test_company_init_rejects_wrong_scope_and_member(
    wiki_client: AsyncClient,
    wiki_client_member: AsyncClient,
) -> None:
    """Инициализация доступна администратору только в default активной компании."""
    body = {"company_id": "system", "language": "ru"}
    member = await wiki_client_member.post(_INIT, headers=_DEFAULT, json=body)
    other = await wiki_client.post(_INIT, headers=_DEFAULT, json={**body, "company_id": "company2"})
    workspace = await wiki_client.post(_INIT, json=body)
    assert [response.status_code for response in (member, other, workspace)] == [403, 403, 403]


async def test_backfill_empty_company_once(
    wiki_di: WikiDi,
    auth_token: str,
    wiki_client_anonymous: AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    """План не пишет данные, повтор пропускает готовое дерево и не восстанавливает корзину."""
    claims = get_token_service().validate_token(auth_token)
    assert claims is not None
    company = await Company.get(claims.company_id)
    assert company is not None
    original = get_context()
    assert await backfill_company(company, di=wiki_di, language=Language.RU, dry_run=True)
    assert not await WikiPage.list_alive_summaries_by_depth_position_and_title_asc(company.company_id, "default")
    registering = company.model_copy(update={"metadata": {"initialization_status": "in_progress"}})
    assert not await backfill_company(registering, di=wiki_di, language=Language.RU, dry_run=False)
    assert await backfill_company(company, di=wiki_di, language=Language.RU, dry_run=False)
    assert get_context() is original
    tree = await WikiPage.list_alive_summaries_by_depth_position_and_title_asc(company.company_id, "default")
    assert len(tree) == 4
    assert tree[0].title == f"Добро пожаловать в {company.name}"
    assert {row.last_edited_by_user_id for row in tree} == {company.owner_user_id}
    assert not await backfill_company(company, di=wiki_di, language=Language.EN, dry_run=False)
    deleted = await wiki_client_anonymous.delete(
        f"{PAGES_URL}/{tree[0].wiki_page_id}", headers={**auth_headers, **_DEFAULT}
    )
    assert deleted.status_code == 204
    assert not await backfill_company(company, di=wiki_di, language=Language.RU, dry_run=False)
    assert not await WikiPage.list_alive_summaries_by_depth_position_and_title_asc(company.company_id, "default")


@pytest.mark.parametrize("workspace", ["default", "project"])
async def test_company_init_preserves_existing_wiki(
    wiki_di: WikiDi,
    auth_token: str,
    wiki_client_anonymous: AsyncClient,
    auth_headers: dict[str, str],
    workspace: str,
) -> None:
    """Обычная страница в любом пространстве защищает компанию и при прямой доставке команды."""
    claims = get_token_service().validate_token(auth_token)
    assert claims is not None
    company = await Company.get(claims.company_id)
    assert company is not None
    if workspace != "default":
        with service_client_asgi_auth_context(auth_headers):
            _ = await wiki_di.namespace_service.get_or_create(workspace)
    client = wiki_client_anonymous
    created = await client.post(
        PAGES_URL, headers={**auth_headers, NAMESPACE_HEADER: workspace},
        json={"title": "Регламент команды", "markdown": "Согласовано"},
    )
    assert created.status_code == 201, created.text
    before = await WikiPage.list_alive_summaries_by_depth_position_and_title_asc(company.company_id, workspace)
    assert not await backfill_company(company, di=wiki_di, language=Language.RU, dry_run=False)
    retry = await client.post(
        _INIT, headers={**auth_headers, **_DEFAULT}, json={"company_id": company.company_id, "language": "ru"}
    )
    assert retry.status_code == 204, retry.text
    assert await WikiPage.list_alive_summaries_by_depth_position_and_title_asc(company.company_id, workspace) == before
    if workspace != "default":
        assert not await WikiPage.list_alive_summaries_by_depth_position_and_title_asc(company.company_id, "default")


async def test_backfill_resumes_interrupted_tree(
    wiki_di: WikiDi, auth_token: str, auth_headers: dict[str, str]
) -> None:
    """После сбоя за первой записью достраиваются только отсутствующие страницы."""
    claims = get_token_service().validate_token(auth_token)
    assert claims is not None
    company = await Company.get(claims.company_id)
    assert company is not None
    with service_client_asgi_auth_context(auth_headers):
        _ = await wiki_di.namespace_service.ensure_default()
        root = await wiki_di.wiki_service.create_page(
            company.company_id, "default", claims.user_id, "Наш справочник",
            parent_page_id=None, content=None, wiki_page_id=starter_page_id(company.company_id, "home"),
        )
    assert await backfill_company(company, di=wiki_di, language=Language.RU, dry_run=False)
    tree = await WikiPage.list_alive_summaries_by_depth_position_and_title_asc(company.company_id, "default")
    assert len(tree) == 4
    assert (tree[0].title, tree[0].updated_at) == (root.title, root.updated_at)
    assert {child.parent_page_id for child in tree[1:]} == {root.wiki_page_id}


async def test_failed_starter_indexing_allows_retry(
    wiki_di: WikiDi, auth_token: str, auth_headers: dict[str, str]
) -> None:
    """RAG отвергает незарегистрированное пространство. От корня не остаётся строки и прав."""
    claims = get_token_service().validate_token(auth_token)
    assert claims is not None
    company = await Company.get(claims.company_id)
    assert company is not None
    root_id = starter_page_id(company.company_id, "home")
    with service_client_asgi_auth_context(auth_headers), pytest.raises(ServiceClientError) as failed:
        await wiki_di.wiki_service.initialize_company(
            company.company_id, "unregistered", claims.user_id, company.name, Language.RU
        )
    assert failed.value.status_code == 403
    assert not await WikiPage.list_unordered_by_ids_including_deleted(company.company_id, [root_id])
    assert not await wiki_di.authz_service.list_tuples(AuthzObject.wiki_page(root_id))
    assert await backfill_company(company, di=wiki_di, language=Language.RU, dry_run=False)
    tree = await WikiPage.list_alive_summaries_by_depth_position_and_title_asc(company.company_id, "default")
    assert len(tree) == 4
