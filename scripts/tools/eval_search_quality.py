"""
Оценка качества платформенного поиска по golden-набору запросов.

Метрики: NDCG@10, MRR@10, Recall@50. Релевантность результата определяется
доменами и путями из golden-файла. Один критерий даёт баллы только один раз.
Оценка учитывает уточнённую выдачу и догрузку до 50 результатов.
Для авторизации в Search используйте переменную окружения SEARCH_EVAL_TOKEN.

Запуск (сервисы подняты через ``make app``):

    uv run python -m scripts.tools.eval_search_quality
    uv run python -m scripts.tools.eval_search_quality --base-url http://localhost:8010 --label after_freshness

Сравнение с baseline: прогнать до и после изменений, сравнить отчёты по ``label``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx2
from pydantic import BaseModel, Field

from core.search import (
    MetaSearchRefineRequest,
    MetaSearchRequest,
    MetaSearchResponse,
    MetaSearchRetrievalOverrides,
    MetaSearchSerpMoreRequest,
)
from core.utils.time import format_instant, utcnow

DEFAULT_GOLDEN_PATH = Path("conf/search_eval/runet_golden.json")
DEFAULT_REPORTS_DIR = Path("reports/search_eval")
DEFAULT_BASE_URL = "http://localhost:8010"

NDCG_K = 10
MRR_K = 10
RECALL_K = 50
PAGE_SIZE = 25


class GoldenRelevantUrl(BaseModel):
    url_substring: str = Field(..., min_length=1)
    grade: int = Field(..., ge=1, le=3)


class GoldenQuery(BaseModel):
    query: str = Field(..., min_length=1)
    recency_sensitive: bool = False
    relevant: list[GoldenRelevantUrl] = Field(..., min_length=1)


class GoldenSet(BaseModel):
    search_index_id: str = Field(..., min_length=1)
    description: str = ""
    queries: list[GoldenQuery] = Field(..., min_length=1)


class QueryEvalResult(BaseModel):
    query: str
    recency_sensitive: bool
    results_count: int
    ndcg_at_10: float
    mrr_at_10: float
    recall_at_50: float
    matched_urls: list[str]
    top_urls: list[str]
    error: str | None = None


class EvalReport(BaseModel):
    label: str
    base_url: str
    search_index_id: str
    generated_at: str
    queries_total: int
    queries_failed: int
    mean_ndcg_at_10: float | None
    mean_mrr_at_10: float | None
    mean_recall_at_50: float | None
    per_query: list[QueryEvalResult]


def _matches(url: str, pattern: str) -> bool:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    domain, _, path = pattern.lower().partition("/")
    if "." in domain:
        if host != domain and not host.endswith("." + domain):
            return False
    elif domain not in host.split("."):
        return False
    return not path or parsed.path.lower().lstrip("/").startswith(path)


def _grades(urls: list[str], relevant: list[GoldenRelevantUrl]) -> list[int]:
    criteria = sorted(relevant, key=lambda entry: entry.grade, reverse=True)
    seen: set[str] = set()
    grades: list[int] = []
    for url in urls:
        match = next((item for item in criteria if _matches(url, item.url_substring)), None)
        if match is None or match.url_substring in seen:
            grades.append(0)
        else:
            seen.add(match.url_substring)
            grades.append(match.grade)
    return grades


def _ndcg(grades: list[int], ideal_grades: list[int], k: int) -> float:
    def dcg(values: list[int]) -> float:
        return sum(
            (2**grade - 1) / math.log2(position + 2)
            for position, grade in enumerate(values[:k])
        )

    ideal = dcg(sorted(ideal_grades, reverse=True))
    if ideal == 0.0:
        return 0.0
    return dcg(grades) / ideal


def _mrr(grades: list[int], k: int) -> float:
    for position, grade in enumerate(grades[:k]):
        if grade > 0:
            return 1.0 / (position + 1)
    return 0.0


async def _ranked_urls(
    client: httpx2.AsyncClient, base_url: str, request: MetaSearchRequest,
) -> list[str]:
    async def post(path: str, body: BaseModel) -> MetaSearchResponse:
        response = await client.post(
            f"{base_url}/search/api/v1/search{path}", json=body.model_dump(mode="json", exclude_none=True),
        )
        _ = response.raise_for_status()
        return MetaSearchResponse.model_validate(response.json())

    preview = await post("", request)
    if not preview.results:
        provider = preview.providers.get("index")
        reason = (provider.error or provider.skip_reason) if provider else None
        raise ValueError(reason or "Search returned no candidates for refinement")
    if not preview.serp_cache_key:
        raise ValueError("Search did not return a refinement key")
    page = await post("/serp/refine", MetaSearchRefineRequest(
        query=request.query, serp_cache_key=preview.serp_cache_key, limit=PAGE_SIZE,
    ))
    if page.rank_stage != "refined" or not page.results:
        raise ValueError("Search did not return a refined ranking")
    urls = [entry.url for entry in page.results]
    while page.has_more and len(urls) < RECALL_K:
        if not page.serp_cache_key:
            raise ValueError("Search did not return a pagination key")
        page = await post("/serp/more", MetaSearchSerpMoreRequest(
            serp_cache_key=page.serp_cache_key, offset=len(urls), limit=min(PAGE_SIZE, RECALL_K - len(urls)),
        ))
        if not page.results or page.offset != len(urls):
            raise ValueError("Search returned an inconsistent result page")
        urls.extend(entry.url for entry in page.results)
    return urls


async def _run_query(
    client: httpx2.AsyncClient,
    base_url: str,
    golden_query: GoldenQuery,
    *,
    search_index_id: str,
    retrieve_limit: int,
) -> QueryEvalResult:
    try:
        request = MetaSearchRequest(
            query=golden_query.query, limit=PAGE_SIZE, retrieve_limit=retrieve_limit,
            providers=["index"], index_ids=[search_index_id],
            retrieval_overrides=MetaSearchRetrievalOverrides(rerank=False),
        )
        urls = await _ranked_urls(client, base_url, request)
        grades = _grades(urls, golden_query.relevant)
    except (httpx2.HTTPError, ValueError) as exc:
        return QueryEvalResult(
            query=golden_query.query,
            recency_sensitive=golden_query.recency_sensitive,
            results_count=0,
            ndcg_at_10=0.0,
            mrr_at_10=0.0,
            recall_at_50=0.0,
            matched_urls=[],
            top_urls=[],
            error=f"{type(exc).__name__}: {exc}",
        )
    ideal_grades = [entry.grade for entry in golden_query.relevant]
    matched = [url for url, grade in zip(urls, grades) if grade > 0]
    return QueryEvalResult(
        query=golden_query.query,
        recency_sensitive=golden_query.recency_sensitive,
        results_count=len(urls),
        ndcg_at_10=round(_ndcg(grades, ideal_grades, NDCG_K), 4),
        mrr_at_10=round(_mrr(grades, MRR_K), 4),
        recall_at_50=round(sum(grade > 0 for grade in grades[:RECALL_K]) / len(ideal_grades), 4),
        matched_urls=matched[:10],
        top_urls=urls[:10],
    )


async def run_eval(
    *,
    golden_path: Path,
    base_url: str,
    label: str,
    reports_dir: Path,
    retrieve_limit: int,
    timeout_seconds: float,
) -> EvalReport:
    golden = GoldenSet.model_validate(json.loads(golden_path.read_text(encoding="utf-8")))
    per_query: list[QueryEvalResult] = []
    token = os.environ.get("SEARCH_EVAL_TOKEN", "").strip()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx2.AsyncClient(timeout=timeout_seconds, headers=headers, trust_env=False) as client:
        for golden_query in golden.queries:
            per_query.append(
                await _run_query(
                    client,
                    base_url,
                    golden_query,
                    search_index_id=golden.search_index_id,
                    retrieve_limit=retrieve_limit,
                )
            )
    succeeded = [item for item in per_query if item.error is None]
    failed_count = len(per_query) - len(succeeded)

    def _mean(values: list[float]) -> float | None:
        if not values:
            return None
        return round(sum(values) / len(values), 4)

    generated_at = utcnow()
    report = EvalReport(
        label=label,
        base_url=base_url,
        search_index_id=golden.search_index_id,
        generated_at=format_instant(generated_at),
        queries_total=len(per_query),
        queries_failed=failed_count,
        mean_ndcg_at_10=_mean([item.ndcg_at_10 for item in succeeded]),
        mean_mrr_at_10=_mean([item.mrr_at_10 for item in succeeded]),
        mean_recall_at_50=_mean([item.recall_at_50 for item in succeeded]),
        per_query=per_query,
    )
    reports_dir.mkdir(parents=True, exist_ok=True)
    timestamp = generated_at.strftime("%Y%m%dT%H%M%S")
    report_path = reports_dir / f"{timestamp}_{label}.json"
    _ = report_path.write_text(
        json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"report: {report_path}")
    print(
        f"label={label} queries={report.queries_total} failed={report.queries_failed} "
        f"NDCG@10={report.mean_ndcg_at_10} MRR@10={report.mean_mrr_at_10} "
        f"Recall@50={report.mean_recall_at_50}"
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Оценка качества платформенного поиска")
    _ = parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN_PATH)
    _ = parser.add_argument("--base-url", type=str, default=DEFAULT_BASE_URL)
    _ = parser.add_argument("--label", type=str, default="baseline")
    _ = parser.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS_DIR)
    _ = parser.add_argument("--retrieve-limit", type=int, default=100)
    _ = parser.add_argument("--timeout-seconds", type=float, default=60.0)
    args = parser.parse_args()
    report = asyncio.run(
        run_eval(
            golden_path=args.golden,
            base_url=args.base_url,
            label=args.label,
            reports_dir=args.reports_dir,
            retrieve_limit=args.retrieve_limit,
            timeout_seconds=args.timeout_seconds,
        )
    )
    if report.queries_failed == report.queries_total:
        print("all queries failed: проверьте доступ, авторизацию, индекс и реранкер", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
