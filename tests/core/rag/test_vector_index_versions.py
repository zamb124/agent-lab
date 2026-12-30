"""Публикация версии и поиск по реальным строкам pgvector."""

import asyncio
from collections.abc import AsyncIterator

import pytest

from core.config.models import RAGProviderConfig
from core.models.embedding_space import EmbeddingSpace
from core.rag.embedding_runtime import RagEmbeddingRuntime
from core.rag.models import RAGSearchOptions, ReembedChunk, VectorDocument
from core.rag.providers.pgvector_provider import LEXICAL_TS_CONFIG, TS_HEADLINE_OPTIONS, PgVectorProvider
from core.rag_indexing_schema import SearchChannelsDefaults
from core.utils.time import utcnow
from tests.fixtures.billing import make_test_billing_service

_FIRST = [1.0, 0.0] + [0.0] * 1022
_SECOND = [0.0, 1.0] + [0.0] * 1022


@pytest.fixture
async def index_scope(unique_id: str) -> AsyncIterator[str]:
    scope = f"versions_{unique_id}"
    try:
        yield scope
    finally:
        _ = await VectorDocument.delete_by_namespace(scope)


async def _write(scope: str, key: str, *, model: str = "a", owner: str | None = None, acl: str = "read") -> None:
    now = utcnow()
    _ = await VectorDocument.replace_chunks([
        VectorDocument(
            vector_document_id=f"{scope}_{key}", namespace_id=scope, document_id=key,
            company_id=owner or scope, content=f"договор {key}", metadata={"acl": acl},
            embedding=_FIRST if model == "a" else _SECOND, embedding_space=model,
            created_at=now, updated_at=now,
        ),
    ])


async def _pending(scope: str, model: str = "b") -> list[ReembedChunk]:
    rows = await VectorDocument.stale_chunks_by_company_rank_asc(
        limit=10000, target_space="a", company_spaces={scope: model},
    )
    return [row for row in rows if row.company_id == scope and row.namespace_id == scope]


async def _visible(scope: str, model: str) -> set[str]:
    semantic, lexical, docs, highlights = await VectorDocument.search_candidates_by_rank_asc(
        namespace_id=scope, embedding_space=model, query_embedding=_FIRST if model == "a" else _SECOND,
        query="договор", lexical_config=LEXICAL_TS_CONFIG, headline_options=TS_HEADLINE_OPTIONS,
        filter_sql=" AND company_id = $7 AND metadata ->> 'acl' = $8", filter_params=[scope, "read"],
        per_channel=10,
    )
    assert set(semantic) == set(lexical) == set(docs) == set(highlights)
    assert all(doc.embedding is None and doc.embedding_space == model for doc in docs.values())
    assert all("**договор**" in text for text in highlights.values())
    return {doc.document_id for doc in docs.values()}


async def test_lexical_search_needs_no_embedding_admission_and_respects_scope(index_scope: str) -> None:
    # No authenticated model context or deployed model exists for this test.
    runtime = RagEmbeddingRuntime(provider="openai", model=index_scope, dimension=1024, cost_origin="platform")
    provider = PgVectorProvider(RAGProviderConfig(enabled=True), runtime, billing_service=make_test_billing_service())
    await _write(index_scope, "allowed", model=runtime.space_id)
    await _write(index_scope, "hidden", model=runtime.space_id, acl="private")
    await _write(index_scope, "previous", model="previous")
    options = RAGSearchOptions(channels=SearchChannelsDefaults(semantic=False, lexical=True), rerank=False)
    hits = await provider.search(index_scope, "договор", search_options=options, filters={"acl": "read"})
    assert [row.document_id for row in hits] == ["allowed"]
    assert hits[0].provenance["channel"] == "lexical"
    assert "**договор**" in str(hits[0].provenance["headline"])
    assert await provider.search(index_scope, "телескоп", search_options=options) == []


async def test_atomic_switch_and_rollback_without_regeneration(index_scope: str) -> None:
    scope = index_scope
    await _write(scope, "one")
    await _write(scope, "two")
    await _write(scope, "other", owner=f"other_{scope}")
    work = await _pending(scope)
    assert len(work) == 2 and not any(row.ready for row in work)
    assert await VectorDocument.stage_embeddings(work[:1], [_SECOND], "b", company_id=scope) == 1
    assert await _pending(scope) == work[1:]
    assert await _visible(scope, "a") == {"one", "two"}
    assert await _visible(scope, "b") == set()
    assert await VectorDocument.stage_embeddings(work[1:], [_SECOND], "b", company_id=scope) == 1
    assert await _visible(scope, "a") == set()
    assert await _visible(scope, "b") == {"one", "two"}
    assert await _pending(scope) == []
    rollback = await _pending(scope, "a")
    assert len(rollback) == 1 and rollback[0].ready
    assert await VectorDocument.stage_embeddings(rollback, [], "a", company_id=scope) == 0
    assert await _visible(scope, "a") == {"one", "two"}
    assert await _visible(scope, "b") == set()
    # Даже готовый снимок B не даёт запоздалому ответу права отменить возврат A.
    assert await VectorDocument.stage_embeddings(work, [_SECOND] * 2, "b", company_id=scope) == 0
    assert await _visible(scope, "b") == set()
    for key in ("one", "two", "other"):
        row, = await VectorDocument.list_for_namespace_and_document_by_chunk_index_asc(scope, key)
        assert row.embedding == _FIRST and row.embedding_space == "a"


async def test_new_changed_deleted_and_same_text_new_acl_during_rebuild(index_scope: str) -> None:
    scope = index_scope
    for key in ("keep", "remove", "restrict"):
        await _write(scope, key)
    work = await _pending(scope)
    await _write(scope, "restrict", acl="deny")
    _ = await VectorDocument.delete_by_namespace_and_document_id(scope, "remove")
    await _write(scope, "new", model="b")
    assert await VectorDocument.stage_embeddings(work, [_SECOND] * 3, "b", company_id=scope) == 1
    assert await _visible(scope, "a") == {"keep"}
    assert await _visible(scope, "b") == set()
    remaining = await _pending(scope)
    assert [item.content for item in remaining] == ["договор restrict"]
    assert await VectorDocument.stage_embeddings(remaining, [_SECOND], "b", company_id=scope) == 1
    assert await _visible(scope, "b") == {"keep", "new"}
    assert await VectorDocument.count_rows_for_namespace(scope) == 3


async def test_rebuild_lexical_channel_only_reads_published_authorized_text(index_scope: str) -> None:
    scope = index_scope
    await _write(scope, "published")
    await _write(scope, "hidden", acl="deny")
    await _write(scope, "foreign", owner=f"other_{scope}")

    async def find(target: str) -> tuple[int, set[str]]:
        semantic, lexical, docs, highlights = await VectorDocument.search_candidates_by_rank_asc(
            namespace_id=scope, embedding_space=target, query_embedding=_SECOND, query="договор",
            lexical_config=LEXICAL_TS_CONFIG, headline_options=TS_HEADLINE_OPTIONS,
            filter_sql=" AND company_id = $7 AND metadata ->> 'acl' = $8", filter_params=[scope, "read"],
            per_channel=10, lexical_during_rebuild=True,
        )
        assert set(lexical) == set(docs) == set(highlights)
        assert all(doc.embedding is None for doc in docs.values())
        return len(semantic), {doc.document_id for doc in docs.values()}

    assert await find("b") == (0, set())
    await _write(scope, "staged", model="b")
    assert await _visible(scope, "b") == set()
    assert await find("b") == (0, {"published"})
    assert await find("unrelated") == (0, set())
    work = await _pending(scope)
    assert await VectorDocument.stage_embeddings(work, [_SECOND] * len(work), "b", company_id=scope) == 2
    assert await find("b") == (2, {"published", "staged"})


async def test_delete_last_missing_chunk_publishes_without_router(index_scope: str) -> None:
    scope = index_scope
    await _write(scope, "one")
    await _write(scope, "two")
    work = await _pending(scope)
    assert await VectorDocument.stage_embeddings(work[:1], [_SECOND], "b", company_id=scope) == 1
    _ = await VectorDocument.delete_by_namespace_and_document_id(scope, "two")
    marker, = await _pending(scope)
    assert marker.ready
    assert await VectorDocument.stage_embeddings([marker], [], "b", company_id=scope) == 0
    assert await _visible(scope, "b") == {"one"}


async def test_concurrent_publish_and_late_response_are_idempotent(index_scope: str) -> None:
    scope = index_scope
    await _write(scope, "one")
    await _write(scope, "two")
    work = await _pending(scope)
    counts = await asyncio.gather(*(
        VectorDocument.stage_embeddings([chunk], [_SECOND], "b", company_id=scope)
        for chunk in (*work, *work)
    ))
    assert sorted(counts) == [0, 0, 1, 1]
    assert await _visible(scope, "b") == {"one", "two"}
    assert await VectorDocument.stage_embeddings(work, [_FIRST] * 2, "c", company_id=scope) == 0
    assert await _visible(scope, "b") == {"one", "two"}


@pytest.mark.parametrize("bad", [[0.0] * 1024, [1.0] * 12, [float("nan")] * 1024, [float("inf")] * 1024])
async def test_invalid_batch_leaves_no_staged_or_published_vectors(index_scope: str, bad: list[float]) -> None:
    scope = index_scope
    await _write(scope, "one")
    await _write(scope, "two")
    work = await _pending(scope)
    with pytest.raises(ValueError, match="finite nonzero"):
        _ = await VectorDocument.stage_embeddings(work, [_SECOND, bad], "b", company_id=scope)
    with pytest.raises(ValueError, match="Incomplete"):
        _ = await VectorDocument.stage_embeddings(work, [_SECOND], "b", company_id=scope)
    assert await VectorDocument.stage_embeddings([], [], "b", company_id=scope) == 0
    assert await _pending(scope) == work
    assert await _visible(scope, "a") == {"one", "two"}


async def test_provider_and_prefix_are_part_of_both_search_channels(index_scope: str) -> None:
    scope = index_scope
    current = EmbeddingSpace(provider="inference", model="one", dimension=1024)
    await _write(scope, "only", model=current.space_id)
    for change in ({"provider": "openrouter"}, {"mrl_output_dimension": 512}):
        other = current.model_copy(update=change)
        assert await _visible(scope, other.space_id) == set()
        candidate, = await _pending(scope, other.space_id)
        assert not candidate.ready and candidate.company_id == scope
    assert await _visible(scope, current.space_id) == {"only"}


async def test_replace_rejects_gaps_duplicate_ids_and_partial_batches_before_removal(index_scope: str) -> None:
    scope = index_scope
    await _write(scope, "one")
    original, = await VectorDocument.list_for_namespace_and_document_by_chunk_index_asc(scope, "one")
    first = original.model_copy(update={"total_chunks": 2, "content": "первая часть"})
    second = first.model_copy(update={"vector_document_id": f"{scope}_2", "chunk_index": 1, "content": "вторая часть"})
    duplicate_id = second.model_copy(update={"vector_document_id": first.vector_document_id})
    for invalid in ([first], [first, first], [second, first], [first, duplicate_id]):
        with pytest.raises(ValueError, match="complete ordered set"):
            _ = await VectorDocument.replace_chunks(invalid)
        assert await VectorDocument.list_for_namespace_and_document_by_chunk_index_asc(scope, "one") == [original]
    assert await VectorDocument.replace_chunks([first, second]) == 1
    assert await VectorDocument.list_for_namespace_and_document_by_chunk_index_asc(scope, "one") == [first, second]
