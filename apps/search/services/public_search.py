"""Typed, stateless transformations of the staged search response."""

from __future__ import annotations

import json
import re
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from apps.search.services.enrichment import SearchResultInsightService, SearchSuggestionService
from core.search.models import (
    MetaSearchProviderStatus,
    SearchMode,
    SearchResultInsight,
    SearchResultInsightsRequest,
    SearchSuggestion,
    SearchSuggestRequest,
    WebSearchResult,
)
from core.search.public import PUBLIC_SEARCH_FLOW_ID

_QUERY_LIMIT = 500
_MAX_SOURCES = 10
type Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, strict=True)]
type Query = Annotated[Text, Field(max_length=_QUERY_LIMIT)]


class _Contract(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class _Turn(_Contract):
    question: Query
    answer: str = Field(max_length=1600)


class SearchInputs(_Contract):
    content: str
    file_names: list[Text]
    history: list[_Turn] = Field(max_length=4)


class GeneratedQuery(_Contract):
    query: Text
    file_context: str


class SearchQuery(_Contract):
    search_standalone_query: Query
    search_effective_query: Query


class PreparedSearch(SearchQuery):
    search_input_step: Literal["query", "files", "followup"]
    search_has_history: bool
    search_user_query: Text
    search_file_names: list[Text]
    search_file_context: str = ""


def build_query(request: GeneratedQuery) -> SearchQuery:
    standalone = " ".join(request.query.split())[:_QUERY_LIMIT].strip()
    effective = standalone
    context = request.file_context.strip()
    if context:
        effective += f"\n\nКраткий контекст приложенных файлов для поиска:\n{context}"
    return SearchQuery(search_standalone_query=standalone, search_effective_query=effective[:_QUERY_LIMIT].strip())


def prepare_inputs(request: SearchInputs) -> PreparedSearch:
    text = re.sub(r"\n?\[FILE\]\n.*?\n\[/FILE\]", "", request.content, flags=re.DOTALL)
    question = re.sub(r"\n{3,}", "\n\n", text).strip() or "проанализировать приложенные файлы"
    query = build_query(GeneratedQuery(query=question, file_context=""))
    return PreparedSearch(
        search_standalone_query=query.search_standalone_query, search_effective_query=query.search_effective_query,
        search_input_step="files" if request.file_names else ("followup" if request.history else "query"),
        search_has_history=bool(request.history), search_user_query=question, search_file_names=request.file_names,
    )


class _Results(_Contract):
    mode: SearchMode
    query: Text
    effective_query: Query
    results: list[WebSearchResult] = Field(max_length=20)
    providers: dict[str, MetaSearchProviderStatus]


class SearchBrief(_Results):
    standalone_query: Query
    language: str
    suggestion_limit: int
    result_limit: int


class _Update(_Contract):
    kind: Literal["public_search_serp_update"] = "public_search_serp_update"
    version: Literal[1] = 1
    flow_id: str = PUBLIC_SEARCH_FLOW_ID
    mode: SearchMode
    query: Text


class _Suggestions(_Update):
    phase: Literal["suggestions"] = "suggestions"
    suggestions: list[SearchSuggestion]
    followups: list[SearchSuggestion]


class _Insights(_Update):
    phase: Literal["insights"] = "insights"
    result_insights: list[SearchResultInsight]


class SearchPrompt(_Contract):
    serp_suggestions: _Suggestions
    serp_insights: _Insights
    search_markdown_sources: str
    search_evidence_json: str
    search_providers_status_json: str


def _source(index: int, result: WebSearchResult) -> str:
    label = " ".join(result.title.replace("[", "(").replace("]", ")").split())
    url = result.url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
    authority = re.split(r"[/#?]", result.url.split("://", 1)[-1], maxsplit=1)[0]
    host = authority.rsplit("@", 1)[-1].lower().removeprefix("www.")
    meta = f"{result.provider}, {host}" if host else result.provider
    return f"{index}. [{label}]({url}) — {meta}"


def prepare_prompt(
    request: SearchBrief, suggestions: SearchSuggestionService, insights: SearchResultInsightService,
) -> SearchPrompt:
    suggested = suggestions.suggest(SearchSuggestRequest(
        query=request.standalone_query, results=request.results, mode=request.mode,
        language=request.language, limit=request.suggestion_limit,
    ))
    ranked = insights.insights(SearchResultInsightsRequest(
        query=request.effective_query, results=request.results, mode=request.mode, limit=request.result_limit,
    ))
    sources = request.results[:_MAX_SOURCES]
    markdown = "\n".join(_source(i, result) for i, result in enumerate(sources, 1))
    evidence = [
        {"source": i, "snippet": result.snippet, "published_at": result.published_at}
        for i, result in enumerate(sources, 1)
    ]
    providers = {key: status.model_dump(mode="json") for key, status in request.providers.items()}
    return SearchPrompt(
        serp_suggestions=_Suggestions(
            mode=request.mode, query=request.query, suggestions=suggested.suggestions, followups=suggested.followups,
        ),
        serp_insights=_Insights(mode=request.mode, query=request.query, result_insights=ranked.insights),
        search_markdown_sources=markdown or "Источники отсутствуют.",
        search_evidence_json=json.dumps(evidence, ensure_ascii=False),
        search_providers_status_json=json.dumps(providers, ensure_ascii=False, indent=2),
    )


class SearchAnswer(_Results):
    answer: Text
    file_context: str
    markdown_sources: Text
    suggestions: list[SearchSuggestion]
    followups: list[SearchSuggestion]
    result_insights: list[SearchResultInsight]


class _Completed(SearchAnswer):
    kind: Literal["public_search_serp"] = "public_search_serp"
    version: Literal[1] = 1
    flow_id: str = PUBLIC_SEARCH_FLOW_ID


class SearchArtifact(_Contract):
    serp_completed: _Completed
    response: str


def build_artifact(request: SearchAnswer) -> SearchArtifact:
    completed = _Completed.model_validate(request.model_dump())
    return SearchArtifact(serp_completed=completed, response=completed.model_dump_json())
