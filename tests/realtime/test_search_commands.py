"""Live Centrifugo RPC + REST identity для всех SEARCH_OPERATIONS.

Hop как у SPA: SESSION JWT → Centrifugo :19000 `platform.event` → bus :9025
→ `POST /search/api/internal/realtime/command` → тот же `op_*`.
REST — Granian search :9010; индекс для meta-поиска наполняется через RAG :9002.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

import pytest
from httpx2 import AsyncClient

from apps.search.realtime.command_router import SEARCH_OPERATIONS
from core.types import JsonObject, require_json_object
from tests.realtime.contracts import (
    CommandResult,
    CommandSession,
    RestMirror,
    empty_payload,
    event_payload,
    expect_json,
    query_params,
    str_field,
)

_API = "/search/api/v1"
_PATH_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_TRANSPORT_MARKER = re.compile(r"[-_ ](?:ws|rest)(?=$|[^a-z0-9])")
_REQUEST_SCOPE_IN_ERROR = re.compile(
    r',?\s*"(?:request_id|trace_id|service)":\s*"(?:[^"\\]|\\.)*"'
    r'|,\s*"observability":\s*\{[^{}]*\}'
)
# Оркестратор crawl подхватывает домены/URL фоном между WS- и REST-вызовом: статусы и метки времени волатильны.
_VOLATILE_KEYS = frozenset(
    {
        "crawl_job_id",
        "crawl_domain_id",
        "crawl_url_id",
        "created_at",
        "updated_at",
        "next_crawl_after",
        "last_discovered_at",
        "last_crawled_at",
        "last_error",
        "crawl_status",
        "fetch_transport",
        "fetch_attempts",
        "next_retry_after",
        "content_hash",
        "extract_content_hash",
        "document_id",
        "extract_title",
        "extract_markdown",
        "indexed_content",
        "status",
        "domains_scheduled",
        "urls_discovered",
        "urls_fetched",
        "urls_indexed",
        "urls_skipped",
        "urls_enriched",
        "urls_enrichment_failed",
        "errors",
        "started_at",
        "finished_at",
        "serp_cache_key",
        "latency_ms",
        "request_id",
        "trace_id",
        "service",
        "observability",
    }
)

CompareMode = Literal["exact", "normalized"]
# body_profile_query: crawl_profile_id уходит query-параметром, остальное (минус path) — тело.
PayloadStrategy = Literal["body_minus_path", "body_profile_query", "query", "none"]
SetupFn = Callable[["LiveCtx"], Awaitable[JsonObject]]


@dataclass(frozen=True)
class OpCase:
    rest: RestMirror[PayloadStrategy]
    setup: SetupFn
    same_resource: bool
    compare: CompareMode
    # Снапшот глобального реестра: read-only пара WS/REST переснимается до равного снапшота,
    # иначе параллельные тесты меняют выдачу между двумя вызовами.
    eventual: bool = False


@dataclass
class LiveCtx:
    client: AsyncClient
    rag_client: AsyncClient
    headers: dict[str, str]
    unique_id: str
    suffix: str


_normalize = CommandResult(_VOLATILE_KEYS, _TRANSPORT_MARKER, error_scope=_REQUEST_SCOPE_IN_ERROR).normalize


def _slug(ctx: LiveCtx, kind: str) -> str:
    return f"idx_{kind}_{ctx.unique_id}_{ctx.suffix}".lower().replace("-", "_")[:63]


async def _create_index(ctx: LiveCtx, kind: str) -> str:
    search_index_id = _slug(ctx, kind)
    response = await ctx.client.post(
        f"{_API}/search-indexes",
        headers=ctx.headers,
        json={
            "search_index_id": search_index_id,
            "display_name": f"Live {kind} {ctx.suffix}",
            "rag_namespace_id": f"{search_index_id}:ns",
            "rag_collection_id": search_index_id,
        },
    )
    body = expect_json(response, ok=(201,), label="create_index")
    return str_field(body, "search_index_id")


async def _create_profile(ctx: LiveCtx, kind: str) -> str:
    search_index_id = await _create_index(ctx, kind)
    crawl_profile_id = f"cr_{search_index_id}"[:64]
    response = await ctx.client.post(
        f"{_API}/crawl/profiles",
        headers=ctx.headers,
        json={
            "crawl_profile_id": crawl_profile_id,
            "search_index_id": search_index_id,
            "seed_source": "manual",
            "browser_fallback_enabled": False,
        },
    )
    body = expect_json(response, ok=(201,), label="create_profile")
    return str_field(require_json_object(body["profile"], "profile"), "crawl_profile_id")


async def _create_domain(ctx: LiveCtx, crawl_profile_id: str, kind: str) -> JsonObject:
    response = await ctx.client.post(
        f"{_API}/crawl/profiles/{crawl_profile_id}/domains",
        headers=ctx.headers,
        json={"domain": f"{kind}-{ctx.unique_id}-{ctx.suffix}.example.com".lower(), "category": "manual"},
    )
    return expect_json(response, ok=(201,), label="create_domain")


async def _add_url(ctx: LiveCtx, crawl_profile_id: str, crawl_domain_id: str, kind: str) -> str:
    response = await ctx.client.post(
        f"{_API}/crawl/domains/{crawl_domain_id}/urls",
        headers=ctx.headers,
        params={"crawl_profile_id": crawl_profile_id},
        json={"urls": [f"https://{kind}-{ctx.unique_id}-{ctx.suffix}.example.com/page".lower()]},
    )
    _ = expect_json(response, ok=(202,), label="add_url")
    listing = await ctx.client.get(
        f"{_API}/crawl/urls",
        headers=ctx.headers,
        params={"crawl_profile_id": crawl_profile_id, "limit": 10, "offset": 0},
    )
    body = expect_json(listing, ok=(200,), label="list_urls")
    items = body.get("items")
    if not isinstance(items, list) or not items:
        raise AssertionError("crawl url list is empty after add")
    first = require_json_object(items[0], "crawl_url")
    return str_field(first, "crawl_url_id")


async def _indexed_search_pool(ctx: LiveCtx, kind: str) -> tuple[str, str, str]:
    """Индекс + документ в RAG, затем поиск до появления результатов: (query, serp_cache_key, search_index_id)."""
    search_index_id = await _create_index(ctx, kind)
    marker = f"live_search_marker_{ctx.unique_id}_{ctx.suffix}"
    text = f"Документ платформенного индекса содержит уникальный маркер {marker} и длинный текст для chunking."
    ingest = await ctx.rag_client.post(
        f"/rag/api/v1/namespaces/{search_index_id}:ns/ingest-text",
        headers=ctx.headers,
        json={
            "text": text,
            "document_name": f"live-{kind}-{ctx.suffix}.md",
            "metadata": {"source_url": f"https://live.test/{ctx.unique_id}/{kind}", "collection_id": search_index_id},
        },
    )
    _ = expect_json(ingest, ok=(200,), label="rag_ingest")
    deadline = asyncio.get_running_loop().time() + 40.0
    while asyncio.get_running_loop().time() < deadline:
        response = await ctx.client.post(
            f"{_API}/search",
            headers=ctx.headers,
            json={"query": text, "limit": 5, "providers": ["index"], "index_ids": [search_index_id]},
        )
        body = expect_json(response, ok=(200,), label="index_search")
        cache_key = body.get("serp_cache_key")
        if body.get("results") and isinstance(cache_key, str) and cache_key:
            return text, cache_key, search_index_id
        await asyncio.sleep(1.0)
    raise AssertionError(f"index search returned no results for {search_index_id}")


async def _setup_profiles_list(ctx: LiveCtx) -> JsonObject:
    _ = await _create_profile(ctx, "plist")
    return {"search_index_id": _slug(ctx, "plist"), "limit": 200, "offset": 0}


async def _setup_profiles_create(ctx: LiveCtx) -> JsonObject:
    search_index_id = await _create_index(ctx, "pcreate")
    return {
        "crawl_profile_id": f"cr_{search_index_id}"[:64],
        "search_index_id": search_index_id,
        "seed_source": "manual",
        "browser_fallback_enabled": False,
    }


async def _setup_profiles_update(ctx: LiveCtx) -> JsonObject:
    crawl_profile_id = await _create_profile(ctx, "pupd")
    return {"crawl_profile_id": crawl_profile_id, "max_domains_per_tick": 3, "denylist_domains": ["spam.example"]}


async def _setup_profiles_summary(ctx: LiveCtx) -> JsonObject:
    return {"crawl_profile_id": await _create_profile(ctx, "psum")}


async def _setup_profiles_tranco_seed(ctx: LiveCtx) -> JsonObject:
    return {"crawl_profile_id": await _create_profile(ctx, "ptranco"), "tranco_limit": 5}


async def _setup_jobs_queue(ctx: LiveCtx) -> JsonObject:
    return {"crawl_profile_id": await _create_profile(ctx, "jqueue"), "trigger": "manual"}


async def _setup_jobs_list(ctx: LiveCtx) -> JsonObject:
    return {"crawl_profile_id": await _create_profile(ctx, "jlist"), "limit": 50, "offset": 0}


async def _setup_jobs_get(ctx: LiveCtx) -> JsonObject:
    crawl_profile_id = await _create_profile(ctx, "jget")
    domain = await _create_domain(ctx, crawl_profile_id, "jget")
    run = await ctx.client.post(
        f"{_API}/crawl/domains/{str_field(domain, 'crawl_domain_id')}/run",
        headers=ctx.headers,
        params={"crawl_profile_id": crawl_profile_id},
    )
    body = expect_json(run, ok=(202,), label="run_domain")
    return {"crawl_job_id": str_field(body, "crawl_job_id")}


async def _setup_domains_list(ctx: LiveCtx) -> JsonObject:
    crawl_profile_id = await _create_profile(ctx, "dlist")
    _ = await _create_domain(ctx, crawl_profile_id, "dlist")
    return {"crawl_profile_id": crawl_profile_id, "limit": 50, "offset": 0}


async def _setup_domains_create(ctx: LiveCtx) -> JsonObject:
    crawl_profile_id = await _create_profile(ctx, "dcreate")
    return {
        "crawl_profile_id": crawl_profile_id,
        "domain": f"dcreate-{ctx.unique_id}-{ctx.suffix}.example.com".lower(),
        "category": "manual",
    }


async def _domain_ref(ctx: LiveCtx, kind: str) -> JsonObject:
    crawl_profile_id = await _create_profile(ctx, kind)
    domain = await _create_domain(ctx, crawl_profile_id, kind)
    return {"crawl_profile_id": crawl_profile_id, "crawl_domain_id": str_field(domain, "crawl_domain_id")}


async def _setup_domains_update(ctx: LiveCtx) -> JsonObject:
    ref = await _domain_ref(ctx, "dupd")
    return {**ref, "status": "paused", "refresh_interval_seconds": 7200}


async def _setup_domains_remove(ctx: LiveCtx) -> JsonObject:
    return await _domain_ref(ctx, "drm")


async def _setup_domains_run(ctx: LiveCtx) -> JsonObject:
    return await _domain_ref(ctx, "drun")


async def _setup_domains_urls_add(ctx: LiveCtx) -> JsonObject:
    ref = await _domain_ref(ctx, "durls")
    return {**ref, "urls": [f"https://durls-{ctx.unique_id}-{ctx.suffix}.example.com/a".lower()]}


async def _setup_urls_list(ctx: LiveCtx) -> JsonObject:
    ref = await _domain_ref(ctx, "ulist")
    _ = await _add_url(ctx, str_field(ref, "crawl_profile_id"), str_field(ref, "crawl_domain_id"), "ulist")
    return {"crawl_profile_id": str_field(ref, "crawl_profile_id"), "limit": 50, "offset": 0}


async def _url_ref(ctx: LiveCtx, kind: str) -> JsonObject:
    ref = await _domain_ref(ctx, kind)
    crawl_url_id = await _add_url(ctx, str_field(ref, "crawl_profile_id"), str_field(ref, "crawl_domain_id"), kind)
    return {"crawl_profile_id": str_field(ref, "crawl_profile_id"), "crawl_url_id": crawl_url_id}


async def _setup_urls_get(ctx: LiveCtx) -> JsonObject:
    return await _url_ref(ctx, "uget")


async def _setup_urls_recrawl(ctx: LiveCtx) -> JsonObject:
    return await _url_ref(ctx, "urecrawl")


async def _setup_seed_import(ctx: LiveCtx) -> JsonObject:
    return {"crawl_profile_id": await _create_profile(ctx, "seed"), "seed_source": "tranco", "tranco_limit": 5}


async def _setup_indexes_list(ctx: LiveCtx) -> JsonObject:
    return {"search_index_id": await _create_index(ctx, "ilist"), "limit": 200, "offset": 0}


async def _setup_indexes_get(ctx: LiveCtx) -> JsonObject:
    return {"search_index_id": await _create_index(ctx, "iget")}


async def _setup_indexes_create(ctx: LiveCtx) -> JsonObject:
    search_index_id = _slug(ctx, "icreate")
    return {
        "search_index_id": search_index_id,
        "display_name": f"Live icreate {ctx.suffix}",
        "rag_namespace_id": f"{search_index_id}:ns",
        "rag_collection_id": search_index_id,
    }


async def _setup_indexes_update(ctx: LiveCtx) -> JsonObject:
    return {"search_index_id": await _create_index(ctx, "iupd"), "description": f"patched-{ctx.suffix}"}


async def _setup_indexes_batch_get(ctx: LiveCtx) -> JsonObject:
    return {"search_index_ids": [await _create_index(ctx, "ibatch")]}


async def _setup_query_search(ctx: LiveCtx) -> JsonObject:
    query, _, search_index_id = await _indexed_search_pool(ctx, "qsearch")
    return {"query": query, "limit": 5, "providers": ["index"], "index_ids": [search_index_id]}


async def _setup_query_serp_more(ctx: LiveCtx) -> JsonObject:
    _, cache_key, _ = await _indexed_search_pool(ctx, "qmore")
    return {"serp_cache_key": cache_key, "offset": 0, "limit": 5}


async def _setup_query_serp_refine(ctx: LiveCtx) -> JsonObject:
    query, cache_key, _ = await _indexed_search_pool(ctx, "qrefine")
    return {"serp_cache_key": cache_key, "query": query, "limit": 5, "offset": 0, "mode": "quick"}


async def _setup_query_serp_click(ctx: LiveCtx) -> JsonObject:
    return {
        "serp_cache_key": f"live-{ctx.unique_id}",
        "query": f"live click {ctx.unique_id}",
        "mode": "quick",
        "url": f"https://live.test/{ctx.unique_id}",
        "position": 1,
        "provider": "index",
        "search_index_id": "runet",
    }


async def _setup_providers_update(ctx: LiveCtx) -> JsonObject:
    _ = ctx
    return {"provider_id": "tavily", "enabled": True, "credential_source": "platform", "timeout_seconds": 12}


async def _setup_providers_order_update(ctx: LiveCtx) -> JsonObject:
    _ = ctx
    return {"provider_order": ["tavily", "serper", "tinyfish", "linkup"]}


async def _setup_providers_reset(ctx: LiveCtx) -> JsonObject:
    _ = ctx
    return {"provider_id": "tavily"}


_CASES: dict[str, OpCase] = {
    "search/crawl_profiles/list_requested": OpCase(
        RestMirror("GET", f"{_API}/crawl/profiles", "query"), _setup_profiles_list, True, "normalized"
    ),
    "search/crawl_profiles/create_requested": OpCase(
        RestMirror("POST", f"{_API}/crawl/profiles", "body_minus_path"), _setup_profiles_create, False, "normalized"
    ),
    "search/crawl_profiles/update_requested": OpCase(
        RestMirror("PATCH", f"{_API}/crawl/profiles/{{crawl_profile_id}}", "body_minus_path"),
        _setup_profiles_update,
        True,
        "normalized",
    ),
    "search/crawl_profiles/summary_requested": OpCase(
        RestMirror("GET", f"{_API}/crawl/profiles/{{crawl_profile_id}}/summary", "none"),
        _setup_profiles_summary,
        True,
        "normalized",
    ),
    "search/crawl_profiles/tranco_seed_requested": OpCase(
        RestMirror("POST", f"{_API}/crawl/profiles/{{crawl_profile_id}}/seed/tranco", "body_minus_path"),
        _setup_profiles_tranco_seed,
        True,
        "normalized",
    ),
    "search/crawl_jobs/queue_requested": OpCase(
        RestMirror("POST", f"{_API}/crawl/jobs", "body_minus_path"), _setup_jobs_queue, True, "normalized"
    ),
    "search/crawl_jobs/list_requested": OpCase(
        RestMirror("GET", f"{_API}/crawl/jobs", "query"), _setup_jobs_list, True, "normalized"
    ),
    "search/crawl_jobs/get_requested": OpCase(
        RestMirror("GET", f"{_API}/crawl/jobs/{{crawl_job_id}}", "none"), _setup_jobs_get, True, "normalized"
    ),
    "search/crawl_domains/list_requested": OpCase(
        RestMirror("GET", f"{_API}/crawl/domains", "query"), _setup_domains_list, True, "normalized"
    ),
    "search/crawl_domains/create_requested": OpCase(
        RestMirror("POST", f"{_API}/crawl/profiles/{{crawl_profile_id}}/domains", "body_minus_path"),
        _setup_domains_create,
        False,
        "normalized",
    ),
    "search/crawl_domains/update_requested": OpCase(
        RestMirror("PATCH", f"{_API}/crawl/domains/{{crawl_domain_id}}", "body_profile_query"),
        _setup_domains_update,
        True,
        "normalized",
    ),
    "search/crawl_domains/remove_requested": OpCase(
        RestMirror("DELETE", f"{_API}/crawl/domains/{{crawl_domain_id}}", "query"),
        _setup_domains_remove,
        False,
        "normalized",
    ),
    "search/crawl_domains/run_requested": OpCase(
        RestMirror("POST", f"{_API}/crawl/domains/{{crawl_domain_id}}/run", "query"),
        _setup_domains_run,
        False,
        "normalized",
    ),
    "search/crawl_domains/urls_add_requested": OpCase(
        RestMirror("POST", f"{_API}/crawl/domains/{{crawl_domain_id}}/urls", "body_profile_query"),
        _setup_domains_urls_add,
        False,
        "normalized",
    ),
    "search/crawl_urls/list_requested": OpCase(
        RestMirror("GET", f"{_API}/crawl/urls", "query"), _setup_urls_list, True, "normalized"
    ),
    "search/crawl_urls/get_requested": OpCase(
        RestMirror("GET", f"{_API}/crawl/urls/{{crawl_url_id}}", "query"), _setup_urls_get, True, "normalized"
    ),
    "search/crawl_urls/recrawl_requested": OpCase(
        RestMirror("POST", f"{_API}/crawl/urls/{{crawl_url_id}}/recrawl", "query"),
        _setup_urls_recrawl,
        True,
        "normalized",
    ),
    "search/crawl_seed/import_requested": OpCase(
        RestMirror("POST", f"{_API}/crawl/seed/import", "body_minus_path"), _setup_seed_import, True, "normalized"
    ),
    "search/indexes/list_requested": OpCase(
        RestMirror("GET", f"{_API}/search-indexes", "query"), _setup_indexes_list, True, "normalized"
    ),
    "search/indexes/get_requested": OpCase(
        RestMirror("GET", f"{_API}/search-indexes/{{search_index_id}}", "none"), _setup_indexes_get, True, "normalized"
    ),
    "search/indexes/create_requested": OpCase(
        RestMirror("POST", f"{_API}/search-indexes", "body_minus_path"), _setup_indexes_create, False, "normalized"
    ),
    "search/indexes/update_requested": OpCase(
        RestMirror("PATCH", f"{_API}/search-indexes/{{search_index_id}}", "body_minus_path"),
        _setup_indexes_update,
        True,
        "normalized",
    ),
    "search/indexes/batch_get_requested": OpCase(
        RestMirror("POST", f"{_API}/search-indexes/batch-get", "body_minus_path"),
        _setup_indexes_batch_get,
        True,
        "normalized",
    ),
    "search/query/search_requested": OpCase(
        RestMirror("POST", f"{_API}/search", "body_minus_path"), _setup_query_search, True, "normalized"
    ),
    "search/query/serp_more_requested": OpCase(
        RestMirror("POST", f"{_API}/search/serp/more", "body_minus_path"), _setup_query_serp_more, True, "normalized"
    ),
    "search/query/serp_refine_requested": OpCase(
        RestMirror("POST", f"{_API}/search/serp/refine", "body_minus_path"),
        _setup_query_serp_refine,
        True,
        "normalized",
    ),
    "search/query/serp_click_requested": OpCase(
        RestMirror("POST", f"{_API}/search/serp/click", "body_minus_path"), _setup_query_serp_click, True, "exact"
    ),
    "search/query/providers_snapshot_requested": OpCase(
        RestMirror("GET", f"{_API}/providers", "none"), empty_payload, True, "exact",
        eventual=True,
    ),
    "search/providers/list_requested": OpCase(
        RestMirror("GET", f"{_API}/providers/company", "none"), empty_payload, True, "exact"
    ),
    "search/providers/update_requested": OpCase(
        RestMirror("PUT", f"{_API}/providers/company/{{provider_id}}", "body_minus_path"),
        _setup_providers_update,
        True,
        "exact",
    ),
    "search/providers/order_update_requested": OpCase(
        RestMirror("PUT", f"{_API}/providers/company/order", "body_minus_path"),
        _setup_providers_order_update,
        True,
        "exact",
    ),
    "search/providers/reset_requested": OpCase(
        RestMirror("DELETE", f"{_API}/providers/company/{{provider_id}}", "none"),
        _setup_providers_reset,
        True,
        "exact",
    ),
}


async def _rest_command(
    *,
    client: AsyncClient,
    headers: dict[str, str],
    rest: RestMirror[PayloadStrategy],
    payload: JsonObject,
) -> JsonObject:
    path_params = {key: str_field(payload, key) for key in _PATH_PLACEHOLDER.findall(rest.url)}
    url = rest.url.format(**path_params)
    json_body: JsonObject | None = None
    query = None
    if rest.strategy == "body_minus_path":
        body: JsonObject = {k: v for k, v in payload.items() if k not in path_params and v is not None}
        json_body = body if body else None
    elif rest.strategy == "body_profile_query":
        body: JsonObject = {
            k: v for k, v in payload.items() if k not in path_params and k != "crawl_profile_id" and v is not None
        }
        json_body = body if body else None
        query = {"crawl_profile_id": str_field(payload, "crawl_profile_id")}
    elif rest.strategy == "query":
        query = query_params(payload, path_params)
    response = await client.request(rest.method, url, headers=headers, json=json_body, params=query)
    return expect_json(response, ok=(200, 201, 202, 204), label=f"REST {rest.method} {url}")


def test_every_search_operation_has_live_case() -> None:
    missing = sorted(set(SEARCH_OPERATIONS) - set(_CASES))
    extra = sorted(set(_CASES) - set(SEARCH_OPERATIONS))
    assert not missing, f"нет live-кейса для {missing}"
    assert not extra, f"лишние live-кейсы {extra}"


@pytest.mark.asyncio
@pytest.mark.timeout(90)
@pytest.mark.parametrize("canonical_type", sorted(_CASES))
async def test_search_op_ws_rest_identical(
    canonical_type: str,
    search_service: None,
    rag_service: None,
    realtime_service: None,
    search_client_http: AsyncClient,
    rag_client_http: AsyncClient,
    command_session: CommandSession,
    unique_id: str,
    search_worker_prerequisites: None,
) -> None:
    _ = search_service, rag_service, realtime_service, search_worker_prerequisites
    case = _CASES[canonical_type]
    ws_ctx = LiveCtx(
        client=search_client_http,
        rag_client=rag_client_http,
        headers=command_session.principal.headers,
        unique_id=unique_id,
        suffix="ws",
    )
    ws_payload = await case.setup(ws_ctx)
    ws_event = await command_session.send(
        canonical_type=canonical_type,
        payload=ws_payload,
    )
    assert str(ws_event["type"]).endswith("_succeeded"), (
        f"WS {canonical_type} вернул {ws_event['type']}: {ws_event.get('payload')}"
    )
    ws_result = event_payload(ws_event)
    if case.same_resource:
        rest_payload = ws_payload
    else:
        rest_payload = await case.setup(
            LiveCtx(
                client=search_client_http,
                rag_client=rag_client_http,
                headers=command_session.principal.headers,
                unique_id=unique_id,
                suffix="rest",
            )
        )
    rest_result = await _rest_command(
        client=search_client_http,
        headers=command_session.principal.headers,
        rest=case.rest,
        payload=rest_payload,
    )
    if canonical_type in ("search/crawl_profiles/list_requested", "search/indexes/list_requested"):
        assert ws_result["total"] == rest_result["total"] == 1
    if case.eventual:
        def _equal(a: JsonObject, b: JsonObject) -> bool:
            return a == b if case.compare == "exact" else _normalize(a) == _normalize(b)

        attempts = 0
        while not _equal(ws_result, rest_result) and attempts < 5:
            attempts += 1
            await asyncio.sleep(0.25)
            ws_event = await command_session.send(
                canonical_type=canonical_type,
                payload=ws_payload,
            )
            assert str(ws_event["type"]).endswith("_succeeded")
            ws_result = event_payload(ws_event)
            rest_result = await _rest_command(
                client=search_client_http,
                headers=command_session.principal.headers,
                rest=case.rest,
                payload=rest_payload,
            )
    if case.compare == "exact":
        assert ws_result == rest_result, f"WS != REST для {canonical_type}\nWS: {ws_result}\nREST: {rest_result}"
    else:
        assert _normalize(ws_result) == _normalize(rest_result), (
            f"WS != REST для {canonical_type}\nWS: {ws_result}\nREST: {rest_result}"
        )


@pytest.mark.asyncio
@pytest.mark.timeout(30)
async def test_search_index_missing_failed_terminal(
    search_service: None,
    realtime_service: None,
    system_commands: CommandSession,
    unique_id: str,
) -> None:
    _ = search_service, realtime_service
    event = await system_commands.send(
        canonical_type="search/indexes/get_requested",
        payload={"search_index_id": f"missing_{unique_id}".lower().replace("-", "_")},
    )
    assert event["type"] == "search/indexes/get_failed"
    assert event_payload(event)["error_code"] == "not_found"
