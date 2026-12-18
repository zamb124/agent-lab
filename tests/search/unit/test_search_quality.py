"""Проверки расчёта метрик на общем контракте Search."""

import json

import httpx2
import pytest

from scripts.tools.eval_search_quality import (
    GoldenQuery,
    GoldenRelevantUrl,
    _grades,
    _ndcg,
    _run_query,
)


@pytest.mark.unit
def test_golden_ranking_counts_a_target_once_and_rejects_unrelated_hosts() -> None:
    targets = [
        GoldenRelevantUrl(url_substring="example.org/docs", grade=3),
        GoldenRelevantUrl(url_substring="second.test", grade=2),
    ]
    urls = [
        "https://example.org/docs/start",
        "https://news.example.org/docs/repeat",
        "https://notsecond.test/",
        "https://unrelated.org/?ref=second.test",
        "https://second.test/answer",
    ]
    grades = _grades(urls, targets)
    assert grades == [3, 0, 0, 0, 2]
    assert 0 < _ndcg(grades, [3, 2], 10) < 1
    assert _ndcg(_grades([urls[0]] * 10, targets[:1]), [3], 10) == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_quality_uses_refined_key_and_finds_rank_fifty() -> None:
    def respond(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        more = request.url.path.endswith("/serp/more")
        refined = request.url.path.endswith("/serp/refine")
        if more:
            assert body == {"serp_cache_key": "final", "offset": 25, "limit": 25}
        elif refined:
            assert body["serp_cache_key"] == "preview"
        else:
            assert body["retrieval_overrides"]["rerank"] is False
        offset = 25 if more else 0
        return httpx2.Response(200, json={
            "query": "test",
            "results": [
                {"title": "test", "url": f"https://example.org/{i}", "provider": "index", "provider_rank": i}
                for i in range(offset + 1, offset + 26)
            ],
            "providers": {}, "total_count": 60, "has_more": True, "offset": offset, "limit": 25,
            "serp_cache_key": "final" if refined or more else "preview",
            "rank_stage": "refined" if refined else "preview",
        })

    golden = GoldenQuery(query="test", relevant=[GoldenRelevantUrl(url_substring="example.org/50", grade=3)])
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as client:
        result = await _run_query(client, "http://test", golden, search_index_id="runet", retrieve_limit=100)
    assert result.error is None
    assert result.results_count == 50
    assert result.recall_at_50 == 1
    assert result.ndcg_at_10 == result.mrr_at_10 == 0
