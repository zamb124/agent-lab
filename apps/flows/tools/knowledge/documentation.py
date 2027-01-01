"""Tools Lara для публичного documentation assistant."""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.sandbox_tool import SandboxTool
from core.ai.platform_config import require_ai_platform
from core.clients.rag_client import RagClient
from core.docs.assistant import (
    DOCS_RAG_NAMESPACE_ID,
    docs_collection_for_language,
    docs_search_card_blocks,
    docs_url_for_page,
    normalize_docs_language,
)
from core.rag.models import RAGSearchOptions, RAGSearchResult
from core.rag.search_options_resolver import resolve_platform_search_options
from core.types import JsonObject, require_json_array

_DOCS_SEARCH_DESCRIPTION = """
Ищет только по публичной документации Linnex/NetWorkle и возвращает найденные
страницы с прямыми URL для перехода пользователя.

Когда вызывать:
- перед любым ответом по возможностям платформы, документации, API, сценариям или инструкциям;
- когда пользователь просит ссылку, раздел, страницу, пример или пошаговую инструкцию.

Ответ:
- results: фрагменты документации с title, url, content, score;
- blocks: карточки страниц для embed-чата, чтобы пользователь мог открыть нужные страницы.

Не используй этот tool для поиска вне документации.
Ошибки HTTP/ServiceClient пробрасываются.
""".strip()


class DocsSearchArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(
        ...,
        min_length=1,
        description="Короткий смысловой запрос по документации.",
    )
    limit: int = Field(
        5,
        ge=1,
        le=8,
        description="Сколько фрагментов вернуть. Обычно 3-5 достаточно.",
    )
    language: str | None = Field(
        None,
        description="Язык документации: ru, en или auto. Если не задан, берется язык страницы.",
    )


class DocsPrepareContextArgs(DocsSearchArgs):
    """Аргументы детерминированного поиска по docs перед LLM-вызовом ответа."""


def _result_item(raw: RAGSearchResult, *, current_page_url: str, language: str) -> JsonObject:
    attributes = raw.attributes
    source_url = attributes["source_url"]
    title = attributes["page_title"]
    if not isinstance(source_url, str) or not source_url.strip():
        raise ValueError("docs_search requires a source_url")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("docs_search requires a page_title")
    page_path = attributes["page_path"]
    if not isinstance(page_path, str):
        raise ValueError("docs_search requires a page_path")
    url = docs_url_for_page(
        page_path=page_path,
        language=language,
        current_page_url=current_page_url,
        canonical_url=source_url,
    )
    return {
        "title": title,
        "url": url,
        "canonical_url": source_url,
        "content": raw.content,
        "score": raw.score,
        "document_id": raw.document_id,
        "chunk_id": raw.chunk_id,
        "page_path": page_path,
    }


def _prompt_context_from_results(results: list[JsonObject], *, language: str) -> tuple[str, str]:
    is_en = normalize_docs_language(language) == "en"
    if not results:
        empty = (
            "No relevant documentation pages were found for this question."
            if is_en
            else "По этому вопросу не найдено подходящих страниц документации."
        )
        return empty, ""

    context_lines: list[str] = []
    link_lines: list[str] = []
    for index, item in enumerate(results[:5], start=1):
        title = str(item.get("title") or "Documentation").strip()
        url = str(item.get("url") or "").strip()
        content = str(item.get("content") or "").strip()
        excerpt = content[:1200].strip()
        if len(content) > len(excerpt):
            excerpt = f"{excerpt.rstrip()}..."
        context_lines.append(
            "\n".join(
                part
                for part in (
                    f"{index}. {title}",
                    f"URL: {url}" if url else "",
                    excerpt,
                )
                if part
            )
        )
        if url:
            link_lines.append(f"- [{title}]({url})")
    return "\n\n".join(context_lines), "\n".join(link_lines[:3])


async def _search_docs(
    *,
    query: str,
    limit: int,
    language: str | None,
    state: ExecutionState,
    rag_client: RagClient,
) -> JsonObject:
    variables = state.variables
    current_page_url = str(variables.get("page_url") or "").strip()
    resolved_language = normalize_docs_language(
        language,
        variables.get("docs_language"),
        variables.get("interface_language_code"),
        variables.get("user_language"),
        current_page_url,
    )
    collection_id = docs_collection_for_language(resolved_language)
    resolved_search_options = resolve_platform_search_options(
        document_indexing=require_ai_platform().rag.document_indexing,
        per_channel_top_k=max(limit * 3, 8),
        overrides=RAGSearchOptions(rerank=False),
    )
    raw = await rag_client.search(
        DOCS_RAG_NAMESPACE_ID,
        query.strip(),
        limit=limit,
        filters={"collection_id": collection_id},
        channels=resolved_search_options.channels,
        rrf_k=resolved_search_options.rrf_k,
        per_channel_top_k=resolved_search_options.per_channel_top_k,
        rerank=resolved_search_options.rerank,
        rerank_max_candidates=resolved_search_options.rerank_max_candidates,
        retrieval=resolved_search_options.retrieval,
        freshness_weight=resolved_search_options.freshness_weight,
        freshness_half_life_days=resolved_search_options.freshness_half_life_days,
    )

    results: list[JsonObject] = []
    seen_urls: set[str] = set()
    for item in require_json_array(raw["results"], "docs_search.results"):
        result_item = _result_item(
            RAGSearchResult.model_validate(item),
            current_page_url=current_page_url,
            language=resolved_language,
        )
        dedupe_key = str(result_item["url"])
        if dedupe_key in seen_urls:
            continue
        seen_urls.add(dedupe_key)
        results.append(result_item)

    prompt_context, prompt_links = _prompt_context_from_results(
        results,
        language=resolved_language,
    )
    return {
        "query": query.strip(),
        "language": resolved_language,
        "namespace_id": DOCS_RAG_NAMESPACE_ID,
        "collection_id": collection_id,
        "results": results,
        "blocks": docs_search_card_blocks(results, language=resolved_language),
        "prompt_context": prompt_context,
        "prompt_links": prompt_links,
    }


@SandboxTool.declare(
    name="docs_search",
    description=_DOCS_SEARCH_DESCRIPTION,
    tags=["knowledge"],
    parameters_model=DocsSearchArgs,
    effects=["read"],
)
async def docs_search(
    query: str,
    limit: int = 5,
    language: str | None = None,
    *,
    state: ExecutionState,
    rag_client: RagClient,
) -> JsonObject:
    return await _search_docs(
        query=query, limit=limit, language=language, state=state, rag_client=rag_client
    )


@SandboxTool.declare(
    name="docs_prepare_context",
    description=(
        "Детерминированно ищет по публичной документации и возвращает готовый "
        "контекст prompt_context + prompt_links для ответа Lara без LLM tool-calling."
    ),
    tags=["knowledge"],
    parameters_model=DocsPrepareContextArgs,
    effects=["read"],
)
async def docs_prepare_context(
    query: str,
    limit: int = 5,
    language: str | None = None,
    *,
    state: ExecutionState,
    rag_client: RagClient,
) -> JsonObject:
    return await _search_docs(
        query=query, limit=limit, language=language, state=state, rag_client=rag_client
    )
