from apps.search.services.enrichment import (
    SearchResultInsightService,
    SearchSuggestionService,
    _unique_suggestions,
)
from core.search import SearchResultInsightsRequest, SearchSuggestRequest, WebSearchResult


def _result(
    *,
    title: str = "Linnex Search Platform",
    url: str = "https://example.com/search",
    snippet: str = "Linnex public search platform with documents",
    rank: int = 1,
    provider_rank: int = 1,
) -> WebSearchResult:
    return WebSearchResult(
        title=title,
        url=url,
        snippet=snippet,
        display_url=url,
        provider="serper",
        provider_rank=provider_rank,
        rank=rank,
        source_type="organic",
    )


def test_search_suggestion_service_builds_quick_suggestions_without_results() -> None:
    response = SearchSuggestionService().suggest(
        SearchSuggestRequest(query="Linnex поиск", mode="quick", limit=3)
    )

    assert response.mode == "quick"
    assert [item.kind for item in response.suggestions] == [
        "source_check",
        "compare",
        "refine",
    ]
    assert all("Linnex поиск" in item.text for item in response.suggestions)
    assert [item.kind for item in response.followups] == ["follow_up", "follow_up"]


def test_search_suggestion_service_adds_research_and_source_hints() -> None:
    response = SearchSuggestionService().suggest(
        SearchSuggestRequest(
            query="AI поиск",
            mode="research",
            limit=7,
            results=[
                _result(url="https://example.com/a"),
                _result(url="https://docs.example.com/b"),
                _result(url="https://example.com/c"),
            ],
        )
    )

    assert {item.kind for item in response.suggestions} >= {
        "research_plan",
        "deep_dive",
        "source_check",
    }
    assert response.followups[0].kind == "compare"
    assert "example.com и docs.example.com" in response.followups[0].text
    assert "Linnex Search Platform" in response.followups[1].text
    assert all("2026" not in item.text for item in response.suggestions)

    limited = SearchSuggestionService().suggest(
        SearchSuggestRequest(
            query="AI поиск",
            mode="quick",
            limit=1,
            results=[
                _result(url="https://one.example/a"),
                _result(url="https://two.example/b"),
            ],
        )
    )
    assert len(limited.suggestions) == 1


def test_search_result_insight_service_scores_matches_and_actions() -> None:
    response = SearchResultInsightService().insights(
        SearchResultInsightsRequest(
            query="Linnex документы",
            mode="deep",
            results=[
                _result(),
                _result(
                    title="Other result",
                    url="https://other.example/page",
                    snippet="Different content",
                    rank=2,
                    provider_rank=2,
                ),
            ],
        )
    )

    first = response.insights[0]
    second = response.insights[1]
    assert first.matched_terms == ["linnex"]
    assert first.confidence > second.confidence
    assert first.actions == [
        "open_source",
        "summarize_source",
        "ask_source",
        "compare_sources",
        "extract_facts",
    ]
    assert "совпадение по ключевым словам" in first.relevance_hint
    assert "релевантность основана на позиции" in second.relevance_hint


def test_search_result_insight_service_handles_empty_terms_and_invalid_url() -> None:
    response = SearchResultInsightService().insights(
        SearchResultInsightsRequest(
            query="to",
            mode="quick",
            limit=1,
            results=[
                _result(
                    title="Short",
                    url="http://[",
                    snippet="No searchable match",
                    rank=0,
                    provider_rank=4,
                )
            ],
        )
    )

    insight = response.insights[0]
    assert insight.rank == 4
    assert insight.matched_terms == []
    assert insight.actions == ["open_source", "summarize_source", "ask_source"]
    assert insight.relevance_hint.startswith("http://[:")


def test_unique_suggestions_orders_and_deduplicates() -> None:
    suggestions = _unique_suggestions(
        [
            ("one", "refine", 0.4),
            ("two", "compare", 0.9),
            ("one", "source_check", 0.8),
        ]
    )

    assert [item.text for item in suggestions] == ["two", "one"]
    assert suggestions[1].kind == "source_check"


def test_long_search_can_be_refined_in_english_without_overflow() -> None:
    response = SearchSuggestionService().suggest(
        SearchSuggestRequest(query="a" * 500, language="en", results=[_result(title="B" * 400)])
    )
    assert response.suggestions[0].text.endswith("official sources")
    assert response.followups[0].text.startswith("What are the main points")
    assert all(len(item.text) <= 300 for item in response.suggestions + response.followups)


def test_followups_surface_questions_from_ranked_titles_without_repeating_query() -> None:
    response = SearchSuggestionService().suggest(
        SearchSuggestRequest(
            query="Куда сходить в Казани?",
            language="ru",
            results=[
                _result(title="Куда сходить в Казани? — Путеводитель"),
                _result(title="Что посмотреть в дождь? | Казань"),
                _result(title="Сколько стоит поездка на двоих?", url="https://travel.example"),
            ],
        )
    )
    assert [item.text for item in response.followups[:2]] == [
        "Что посмотреть в дождь?",
        "Сколько стоит поездка на двоих?",
    ]
    assert response.followups[2].kind == "compare"
