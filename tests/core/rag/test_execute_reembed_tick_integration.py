"""
Интеграция: ``execute_reembed_tick`` и orphan-cleanup на живом стеке
(Postgres+pgvector+AIEmbeddingClient через ``rag_provider_pgvector``).
"""


from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI, Request
from oxyde import execute_raw
from pydantic import TypeAdapter

from apps.frontend.di import FrontendDi
from apps.rag.di import RagDi
from core.ai.company_settings import (
    METADATA_KEY,
    CompanyAIProviders,
    CompanyEmbeddingOverride,
    encrypt_secret,
)
from core.context import get_context, reset_context, set_context
from core.errors.boundary import PlatformUnavailableError
from core.models.billing_resource_price import BillingResourcePrice
from core.models.context_models import Context
from core.models.embedding_space import EmbeddingSpace
from core.models.identity_models import Company, User
from core.models.inference_model import InferenceModel
from core.rag.constants import RAG_IN_PROCESS_PROVIDER_ID
from core.rag.factory import get_rag_provider
from core.rag.models import RAGSearchOptions, VectorDocument
from core.rag.providers.pgvector_provider import PgVectorProvider
from core.rag.reembed_stale_documents import _run_reembed_round, execute_reembed_tick
from core.rag_indexing_schema import SearchChannelsDefaults
from core.types import JsonObject, parse_json_object, require_json_object
from tests.fixtures.auth import set_test_company_member_roles
from tests.fixtures.billing import make_test_billing_service
from tests.fixtures.emulators import EmulatorServer


@pytest.fixture
async def reembed_namespace(unique_id: str) -> AsyncIterator[str]:
    """The global queue must not retain our stale or unbillable chunks."""
    namespace = f"ns_reembed_{unique_id}"
    try:
        yield namespace
    finally:
        _ = await VectorDocument.delete_by_namespace(namespace)


async def _seed_company(frontend_di: FrontendDi, *, cid: str, balance: float, owner: bool = True) -> str:
    uid = f"u_{cid}"
    roles = ["owner" if owner else "admin"]
    _ = await User.set(User(user_id=uid, name=roles[0], companies={cid: roles}))
    _ = await Company.set(Company(company_id=cid, name=cid, owner_user_id=uid if owner else None, balance=balance))
    await BillingResourcePrice.replace_catalog(cid, {"embedding": {"*": 0.125}})
    await set_test_company_member_roles(frontend_di.authz_service, company_id=cid, user_id=uid, roles=roles)
    return uid


async def _insert_stale_chunk(
    *,
    chunk_id: str,
    namespace_id: str,
    company_id: str | None,
    content: str,
) -> None:
    now = datetime.now(timezone.utc)
    # Read the initial state atomically. Another worker can reembed immediately after commit.
    inserted = await execute_raw(
        """
        INSERT INTO vector_documents (
            vector_document_id, namespace_id, company_id, document_id, document_name, content,
            chunk_index, total_chunks, metadata, created_at, updated_at
        ) VALUES ($1, $2, $3, $4, $5, $6, 0, 1, '{}'::jsonb, $7, $7)
        RETURNING embedding_space, embedding IS NOT NULL AS has_embedding
        """,
        [
            chunk_id,
            namespace_id,
            company_id,
            f"doc_{chunk_id}",
            f"{chunk_id}.txt",
            content,
            now,
        ],
        using="rag",
    )
    assert len(inserted) == 1
    initial = require_json_object(inserted[0], "inserted chunk")
    assert initial["embedding_space"] is None and initial["has_embedding"] is False


async def _chunk_state(chunk_id: str) -> tuple[str | None, bool, bool]:
    """Возвращает ``(embedding_space, has_embedding, exists)``."""
    rows = await execute_raw(
        """
        SELECT embedding_space, embedding IS NOT NULL AS has_embedding
        FROM vector_documents
        WHERE vector_document_id = $1
        """,
        [chunk_id],
        using="rag",
    )
    if not rows:
        return None, False, False
    parsed = require_json_object(rows[0], "stale_chunk")
    embedding_space = parsed["embedding_space"]
    has_embedding = parsed["has_embedding"]
    if embedding_space is not None and not isinstance(embedding_space, str):
        raise TypeError("embedding_space must be a string")
    if not isinstance(has_embedding, bool):
        raise TypeError("has_embedding must be a boolean")
    return embedding_space, has_embedding, True


async def _run_rounds_until_chunk_embedded(
    *,
    chunk_id: str,
    target: str,
    schedule_task_id: str,
) -> None:
    """Гоняет reembed-раунды до эмбеддинга собственного чанка.

    Раунд глобальный (batch по всем stale-чанкам shared таблицы): параллельный
    воркер может заэмбеддить наш чанк раньше нас — written нашего раунда тогда 0.
    Parallel-safe контракт: сходимость состояния собственного чанка.
    """
    for _ in range(20):
        model, has_emb, exists = await _chunk_state(chunk_id)
        assert exists is True
        if model == target and has_emb:
            return
        _, _ = await _run_reembed_round(
            batch_size=2000,
            target_space=target,
            schedule_task_id=schedule_task_id,
            channel="test_worker",
            billing_service=make_test_billing_service(balance_enforcement_enabled=True),
        )
    model, has_emb, _ = await _chunk_state(chunk_id)
    raise AssertionError(
        f"chunk {chunk_id} not reembedded after 20 rounds: model={model}, has_embedding={has_emb}"
    )


@pytest.mark.asyncio
async def test_run_reembed_round_embeds_chunk_for_solvent_company(
    frontend_di: FrontendDi, rag_provider_pgvector: PgVectorProvider, unique_id: str, reembed_namespace: str,
) -> None:
    cid = f"co_reembed_ok_{unique_id}"
    chunk_id = f"reembed_ok_chunk_{unique_id}"
    _ = await _seed_company(frontend_di, cid=cid, balance=50.0)
    await _insert_stale_chunk(
        chunk_id=chunk_id, namespace_id=reembed_namespace, company_id=cid, content="reembed me",
    )
    target = rag_provider_pgvector.embedding_space

    await _run_rounds_until_chunk_embedded(
        chunk_id=chunk_id,
        target=target,
        schedule_task_id=f"t_{unique_id}",
    )
    model, has_emb, exists = await _chunk_state(chunk_id)
    assert exists is True
    assert model == target
    assert has_emb is True


@pytest.mark.asyncio
async def test_run_reembed_round_skips_low_balance_company(
    frontend_di: FrontendDi, rag_provider_pgvector: PgVectorProvider, unique_id: str, reembed_namespace: str,
) -> None:
    cid = f"co_reembed_zero_{unique_id}"
    chunk_id = f"reembed_zero_chunk_{unique_id}"
    _ = await _seed_company(frontend_di, cid=cid, balance=0.0)
    await _insert_stale_chunk(
        chunk_id=chunk_id, namespace_id=reembed_namespace, company_id=cid, content="stays stale",
    )
    target = rag_provider_pgvector.embedding_space
    _, _ = await _run_reembed_round(
        batch_size=2000,
        target_space=target,
        schedule_task_id=f"t_{unique_id}",
        channel="test_worker",
        billing_service=make_test_billing_service(balance_enforcement_enabled=True),
    )
    model, _, exists = await _chunk_state(chunk_id)
    assert exists is True
    assert model is None


@pytest.mark.asyncio
async def test_run_reembed_round_skips_company_without_billing_owner(
    frontend_di: FrontendDi, rag_provider_pgvector: PgVectorProvider, unique_id: str, reembed_namespace: str,
) -> None:
    cid = f"co_reembed_no_owner_{unique_id}"
    chunk_id = f"reembed_no_owner_chunk_{unique_id}"
    _ = await _seed_company(frontend_di, cid=cid, balance=20.0, owner=False)
    await _insert_stale_chunk(
        chunk_id=chunk_id, namespace_id=reembed_namespace, company_id=cid, content="no owner stale",
    )
    target = rag_provider_pgvector.embedding_space
    _, _ = await _run_reembed_round(
        batch_size=2000,
        target_space=target,
        schedule_task_id=f"t_{unique_id}",
        channel="test_worker",
        billing_service=make_test_billing_service(balance_enforcement_enabled=True),
    )
    model, _, exists = await _chunk_state(chunk_id)
    assert exists is True
    assert model is None


@pytest.mark.asyncio
@pytest.mark.usefixtures("frontend_di")
async def test_run_reembed_round_skips_chunk_with_missing_company(
    rag_provider_pgvector: PgVectorProvider, unique_id: str, reembed_namespace: str,
) -> None:
    """Чанк указывает на несуществующую компанию — skip, чанк остаётся stale."""
    cid_missing = f"co_missing_{unique_id}"
    chunk_id = f"missing_co_chunk_{unique_id}"
    await _insert_stale_chunk(
        chunk_id=chunk_id, namespace_id=reembed_namespace, company_id=cid_missing,
        content="dangling company stale",
    )
    target = rag_provider_pgvector.embedding_space
    _, _ = await _run_reembed_round(
        batch_size=2000,
        target_space=target,
        schedule_task_id=f"t_{unique_id}",
        channel="test_worker",
        billing_service=make_test_billing_service(balance_enforcement_enabled=True),
    )
    model, _, exists = await _chunk_state(chunk_id)
    assert exists is True
    assert model is None


@pytest.mark.asyncio
async def test_run_reembed_round_one_bad_company_does_not_fail_others(
    frontend_di: FrontendDi, rag_provider_pgvector: PgVectorProvider, unique_id: str, reembed_namespace: str,
) -> None:
    """Группа без owner не валит обработку соседних компаний."""
    cid_bad = f"co_mix_bad_{unique_id}"
    cid_good = f"co_mix_good_{unique_id}"
    _ = await _seed_company(frontend_di, cid=cid_bad, balance=20.0, owner=False)
    _ = await _seed_company(frontend_di, cid=cid_good, balance=20.0)
    chunk_bad = f"mix_bad_chunk_{unique_id}"
    chunk_good = f"mix_good_chunk_{unique_id}"
    await _insert_stale_chunk(chunk_id=chunk_bad, namespace_id=reembed_namespace,
                              company_id=cid_bad, content="bad group")
    await _insert_stale_chunk(chunk_id=chunk_good, namespace_id=reembed_namespace,
                              company_id=cid_good, content="good group")
    target = rag_provider_pgvector.embedding_space
    await _run_rounds_until_chunk_embedded(
        chunk_id=chunk_good,
        target=target,
        schedule_task_id=f"t_{unique_id}",
    )
    bad_model, _, _ = await _chunk_state(chunk_bad)
    good_model, good_has_emb, _ = await _chunk_state(chunk_good)
    assert bad_model is None
    assert good_model == target
    assert good_has_emb is True


@pytest.mark.asyncio
@pytest.mark.usefixtures("frontend_di")
async def test_execute_reembed_tick_requires_schedule_task_id() -> None:
    with pytest.raises(ValueError, match="schedule_task_id"):
        _ = await execute_reembed_tick(
            channel="t", schedule_task_id="  ",
            billing_service=make_test_billing_service(),
        )
    with pytest.raises(ValueError, match="schedule_task_id"):
        _ = await execute_reembed_tick(
            channel="t", schedule_task_id="",
            billing_service=make_test_billing_service(),
        )


@pytest.mark.asyncio
@pytest.mark.usefixtures("frontend_di")
async def test_execute_reembed_tick_requires_channel() -> None:
    with pytest.raises(ValueError, match="channel"):
        _ = await execute_reembed_tick(
            channel="  ", schedule_task_id="t",
            billing_service=make_test_billing_service(),
        )


@pytest.mark.asyncio
async def test_execute_reembed_tick_full_run_embeds_chunk(
    frontend_di: FrontendDi, rag_provider_pgvector: PgVectorProvider, unique_id: str, reembed_namespace: str,
) -> None:
    """End-to-end: execute_reembed_tick через настоящий контейнер и фабрику pgvector."""
    from core.config import get_settings

    settings = get_settings()
    assert settings.rag.ttl.reembed_enabled is True, (
        "reembed_enabled must be true; set RAG__TTL__REEMBED_ENABLED=true"
    )

    cid = f"co_e2e_{unique_id}"
    chunk_id = f"e2e_chunk_{unique_id}"
    _ = await _seed_company(frontend_di, cid=cid, balance=50.0)

    company = await Company.get(cid)
    assert company is not None
    assert company.balance > 0

    await _insert_stale_chunk(
        chunk_id=chunk_id, namespace_id=reembed_namespace, company_id=cid, content="e2e content",
    )

    provider_raw = get_rag_provider(RAG_IN_PROCESS_PROVIDER_ID, billing_service=make_test_billing_service())
    assert isinstance(provider_raw, PgVectorProvider)
    assert provider_raw.embedding_space == rag_provider_pgvector.embedding_space

    # Тик глобальный: параллельный воркер может заэмбеддить наш чанк раньше —
    # тогда reembedded нашего тика 0. Parallel-safe контракт: сходимость
    # состояния собственного чанка за ограниченное число тиков.
    target = rag_provider_pgvector.embedding_space
    for _ in range(20):
        result = await execute_reembed_tick(
            channel="test_worker_e2e",
            schedule_task_id=f"e2e_{unique_id}",
            billing_service=make_test_billing_service(),
        )
        if result["skipped"]:
            pytest.fail(f"execute_reembed_tick skipped unexpectedly: {result}")
        assert isinstance(result.get("by_company_written"), dict)
        assert result.get("target_embedding_model") == rag_provider_pgvector.embedding_client.model
        model, has_emb, _ = await _chunk_state(chunk_id)
        if model == target and has_emb:
            break
    model, has_emb, _ = await _chunk_state(chunk_id)
    assert model == target
    assert has_emb is True


@pytest.mark.asyncio
@pytest.mark.usefixtures("rag_provider_pgvector")
async def test_orphan_cleanup_tick_removes_orphan_company_chunks(
    unique_id: str, rag_worker_di: RagDi, reembed_namespace: str,
) -> None:
    from apps.rag.tasks.maintenance_tasks import rag_cleanup_orphan_company_chunks_tick

    chunk_null = f"orphan_null_{unique_id}"
    chunk_empty = f"orphan_empty_{unique_id}"
    await _insert_stale_chunk(chunk_id=chunk_null, namespace_id=reembed_namespace,
                              company_id=None, content="null")
    await _insert_stale_chunk(chunk_id=chunk_empty, namespace_id=reembed_namespace,
                              company_id="", content="empty")

    # Cleanup глобальный: чужой параллельный batch может удалить наши строки
    # раньше нас (deleted нашего тика тогда < 2). Сходимость собственных строк.
    for _ in range(50):
        result = await rag_cleanup_orphan_company_chunks_tick(
            schedule_task_id=f"orph_{unique_id}",
            di=rag_worker_di,
        )
        assert result["skipped"] is False
        _, _, exists_null = await _chunk_state(chunk_null)
        _, _, exists_empty = await _chunk_state(chunk_empty)
        if not exists_null and not exists_empty:
            break

    _, _, exists_null = await _chunk_state(chunk_null)
    _, _, exists_empty = await _chunk_state(chunk_empty)
    assert exists_null is False
    assert exists_empty is False


@pytest.mark.asyncio
async def test_orphan_cleanup_tick_requires_schedule_task_id(rag_worker_di: RagDi) -> None:
    from apps.rag.tasks.maintenance_tasks import rag_cleanup_orphan_company_chunks_tick

    with pytest.raises(ValueError, match="schedule_task_id"):
        _ = await rag_cleanup_orphan_company_chunks_tick(schedule_task_id="  ", di=rag_worker_di)
    with pytest.raises(ValueError, match="schedule_task_id"):
        _ = await rag_cleanup_orphan_company_chunks_tick(schedule_task_id="", di=rag_worker_di)


@pytest.mark.asyncio
async def test_reembed_keeps_company_model_with_zero_balance_and_restores_context(
    frontend_di: FrontendDi, rag_provider_pgvector: PgVectorProvider, unique_id: str, emulator_server: EmulatorServer,
) -> None:
    supplier = FastAPI()
    requests: list[JsonObject] = []

    @supplier.post("/embeddings")
    async def embed(request: Request) -> JsonObject:
        assert request.headers["authorization"] == "Bearer fixture-only"
        payload = parse_json_object(await request.body())
        assert payload == {"model": "private/batch", "input": ["company document"]}
        requests.append(payload)
        return {"data": [{"index": 0, "embedding": [1.0] + [0.0] * 1023}]}

    with emulator_server.serve(supplier) as origin:
        try:
            await _exercise_company_reembed(frontend_di, rag_provider_pgvector, unique_id, origin)
            assert len(requests) == 1
        finally:
            for prefix in ("private", "managed"):
                _ = await VectorDocument.delete_by_namespace(f"ns_{prefix}_{unique_id}")


async def _exercise_company_reembed(
    frontend_di: FrontendDi, rag_provider_pgvector: PgVectorProvider, unique_id: str, origin: str,
) -> None:
    initial = get_context()
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    target = rag_provider_pgvector.embedding_space
    companies = [f"private_{unique_id}", f"managed_{unique_id}"]
    for cid in companies:
        _ = await _seed_company(frontend_di, cid=cid, balance=0.0)
        if cid == companies[0]:
            company = await Company.get(cid)
            assert company is not None
            override = CompanyEmbeddingOverride(
                provider="aitunnel", model="private/batch", dimension=1024, base_url=origin,
                api_key_encrypted=encrypt_secret("fixture-only"),
            )
            company.metadata[METADATA_KEY] = CompanyAIProviders(embedding=override).to_metadata_dict()
            _ = await Company.set(company)
        await _insert_stale_chunk(
            chunk_id=f"chunk_{cid}", namespace_id=f"ns_{cid}", company_id=cid, content="company document",
        )
    async with asyncio.TaskGroup() as jobs:
        for worker in range(2):
            _ = jobs.create_task(_run_reembed_round(
                batch_size=10000, target_space=target,
                schedule_task_id=f"test_{unique_id}_{worker}", channel="test_worker", billing_service=billing,
            ))
    assert get_context() is initial
    private_id = f"chunk_{companies[0]}"
    private_space = EmbeddingSpace(provider="aitunnel", model="private/batch", dimension=1024).space_id
    assert await _chunk_state(private_id) == (private_space, True, True)
    assert await _chunk_state(f"chunk_{companies[1]}") == (None, False, True)
    rows = await VectorDocument.stale_chunks_by_company_rank_asc(
        limit=10000, target_space=target, company_spaces=await Company.embedding_space_overrides(),
    )
    assert private_id not in {row.vector_document_id for row in rows}
    managed = next(row for row in rows if row.company_id == companies[1])
    with pytest.raises(ValueError, match="company boundaries"):
        _ = await VectorDocument.stage_embeddings([managed], [[1.0] * 1024], target, company_id=companies[0])
    assert await _chunk_state(private_id) == (private_space, True, True)


@pytest.mark.asyncio
async def test_router_switches_same_model_between_managed_and_company_and_restores_vectors(
    frontend_di: FrontendDi, rag_provider_pgvector: PgVectorProvider, unique_id: str, emulator_server: EmulatorServer,
) -> None:
    cid = f"switch_{unique_id}"
    namespace = f"index_{unique_id}"
    uid = await _seed_company(frontend_di, cid=cid, balance=50.0)
    user = await User.get(uid)
    company = await Company.get(cid)
    assert user and company
    billing = make_test_billing_service(balance_enforcement_enabled=True)
    model = rag_provider_pgvector.embedding_client.model
    requests: list[list[str]] = []
    supplier = FastAPI()

    @supplier.post("/embeddings")
    async def embed(request: Request) -> JsonObject:
        assert request.headers["authorization"] == "Bearer fixture-only"
        payload = parse_json_object(await request.body())
        assert payload["model"] == model
        texts = TypeAdapter(list[str]).validate_python(payload["input"], strict=True)
        requests.append(texts)
        return {"data": [
            {"index": i, "embedding": ([0.0, 1.0] if "доставка" in text else [1.0, 0.0]) + [0.0] * 1022}
            for i, text in reversed(list(enumerate(texts)))
        ]}

    async def switch(profile: CompanyEmbeddingOverride | None) -> Company:
        current = await Company.get(cid)
        assert current
        current.metadata[METADATA_KEY] = CompanyAIProviders(embedding=profile).to_metadata_dict()
        _ = await Company.set(current)
        _ = await _run_reembed_round(
            batch_size=10000, target_space=rag_provider_pgvector.embedding_space,
            schedule_task_id=f"switch_{unique_id}_{len(requests)}", channel="test_worker", billing_service=billing,
        )
        return current

    async def vectors() -> list[list[float] | None]:
        return [
            (await VectorDocument.list_for_namespace_and_document_by_chunk_index_asc(namespace, key))[0].embedding
            for key in ("one", "two")
        ]

    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        managed = get_rag_provider(RAG_IN_PROCESS_PROVIDER_ID, billing_service=billing)
        assert isinstance(managed, PgVectorProvider)
        for key, text in (("one", "возврат товара"), ("two", "доставка заказа")):
            _ = await managed.upload_document_from_text(
                namespace, text, metadata={"company_id": cid, "document_id": key},
            )
        original = await vectors()
        assert all(original) and original[0] != original[1]
        with emulator_server.serve(supplier) as origin:
            private = await switch(CompanyEmbeddingOverride(
                provider="aitunnel", model=model, dimension=1024, base_url=origin,
                api_key_encrypted=encrypt_secret("fixture-only"),
            ))
            assert len(requests) == 1 and sorted(requests[0]) == ["возврат товара", "доставка заказа"]
            assert await vectors() == [[1.0, 0.0] + [0.0] * 1022, [0.0, 1.0] + [0.0] * 1022]
            private_token = set_context(Context(user=user, active_company=private, channel="test"))
            try:
                selected = get_rag_provider(RAG_IN_PROCESS_PROVIDER_ID, billing_service=billing)
                assert isinstance(selected, PgVectorProvider) and selected.embedding_space != managed.embedding_space
                results = await selected.search(
                    namespace, "доставка", filters={"company_id": cid},
                    search_options=RAGSearchOptions(channels=SearchChannelsDefaults(semantic=True, lexical=True)),
                )
                assert [result.document_id for result in results] == ["two", "one"]
            finally:
                reset_context(private_token)
            assert len(requests) == 2
            before = await Company.get(cid)
            _ = await switch(None)
            after = await Company.get(cid)
            assert before and after and before.balance == after.balance
            assert await vectors() == original and len(requests) == 2
            assert await managed.search(namespace, "доставка", filters={"company_id": cid})
    finally:
        reset_context(token)
        _ = await VectorDocument.delete_by_namespace(namespace)


@pytest.mark.asyncio
async def test_reembed_preserves_completed_batch_on_invalid_next_response(
    frontend_di: FrontendDi, rag_provider_pgvector: PgVectorProvider, unique_id: str,
    emulator_server: EmulatorServer, reembed_namespace: str,
) -> None:
    supplier = FastAPI()
    requests: list[list[str]] = []
    limit = rag_provider_pgvector.embedding_client.BATCH_SIZE
    cid = f"batch_{unique_id}"

    @supplier.post("/embeddings")
    async def embed(request: Request) -> JsonObject:
        texts = TypeAdapter(list[str]).validate_python(parse_json_object(await request.body())["input"])
        requests.append(texts)
        if len(requests) == 2:
            return {"data": []}
        return {"data": [{"index": i, "embedding": [1.0] + [0.0] * 1023} for i in range(len(texts))]}

    async def run() -> None:
        _ = await _run_reembed_round(
            batch_size=2000, target_space=rag_provider_pgvector.embedding_space,
            schedule_task_id=unique_id, channel="test_worker",
            billing_service=make_test_billing_service(balance_enforcement_enabled=True),
        )

    with emulator_server.serve(supplier) as origin:
        _ = await _seed_company(frontend_di, cid=cid, balance=0.0)
        company = await Company.get(cid)
        assert company is not None
        override = CompanyEmbeddingOverride(
            provider="aitunnel", model="private/batch", dimension=1024, base_url=origin,
            api_key_encrypted=encrypt_secret("fixture-only"),
        )
        company.metadata[METADATA_KEY] = CompanyAIProviders(embedding=override).to_metadata_dict()
        _ = await Company.set(company)
        for i in range(limit + 1):
            await _insert_stale_chunk(
                chunk_id=f"{cid}_{i:04d}", namespace_id=reembed_namespace, company_id=cid, content=f"text {i}",
            )
        with pytest.raises(PlatformUnavailableError):
            await run()
        assert await _chunk_state(f"{cid}_0000") == (None, False, True)
        await run()
        assert [len(batch) for batch in requests] == [limit, 1, 1]
        assert requests[1] == requests[2]
        assert (await _chunk_state(f"{cid}_0000"))[1]


@pytest.mark.asyncio
async def test_local_reembed_yields_to_warmup_and_resumes_next_tick(
    frontend_di: FrontendDi, rag_provider_pgvector: PgVectorProvider, unique_id: str, reembed_namespace: str,
) -> None:
    cid = f"co_warmup_{unique_id}"
    target = rag_provider_pgvector.embedding_space
    client = rag_provider_pgvector.embedding_client
    _ = await _seed_company(frontend_di, cid=cid, balance=50.0)
    placement = InferenceModel(
        model_id=unique_id, api_model_id=f"busy-{unique_id}", hf_model_id="fixture/model",
        kind="tts", status="warming", generation=unique_id,
    )
    _ = await InferenceModel.set(placement)
    try:
        assert await client.defer_background_batch()
        await _insert_stale_chunk(
            chunk_id=unique_id, namespace_id=reembed_namespace, company_id=cid, content="scheduled during warmup",
        )
        _, written = await _run_reembed_round(
            batch_size=2000, target_space=target, schedule_task_id=unique_id,
            channel="test_worker", billing_service=make_test_billing_service(),
        )
        assert cid not in written
        assert await _chunk_state(unique_id) == (None, False, True)
        placement.status = "ready"
        placement.candidate_status = "warming"
        _ = await InferenceModel.set(placement)
        assert await client.defer_background_batch()
    finally:
        _ = await InferenceModel.delete_by_id(unique_id)
    await _run_rounds_until_chunk_embedded(chunk_id=unique_id, target=target, schedule_task_id=unique_id)
