"""Real LitServe weights and the production pgvector search, without the test embedder."""

from datetime import UTC, datetime

import pytest
from httpx2 import ASGITransport, AsyncClient

from apps.provider_litserve.provider_litserve_asgi import create_provider_litserve_asgi_app
from apps.provider_litserve.provider_litserve_http_schemas import OpenAIEmbeddingsResponseBody
from core.config.models import ProviderLitserveInfraConfig
from core.rag.models import VectorDocument


@pytest.mark.asyncio
@pytest.mark.network
async def test_semantic_paraphrases_with_real_embeddings(
    ns_name: str, rag_company_id: str, unique_id: str,
) -> None:
    pairs = [
        ("Когда вернут деньги за товар?", "Срок возмещения покупателю уплаченной суммы составляет десять дней."),
        ("Как расторгнуть договор?", "Прекращение соглашения возможно по взаимному согласию сторон."),
        ("Где находится склад?", "Адрес помещения для хранения продукции — улица Лесная, дом пять."),
    ]
    config = ProviderLitserveInfraConfig(backend="flagllm")
    model = config.embedding_openai_model_id
    app = create_provider_litserve_asgi_app(cfg=config)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/v1/embeddings", json={"model": model, "input": [value for pair in pairs for value in pair]},
        )
    assert response.status_code == 200, response.text
    result = OpenAIEmbeddingsResponseBody.model_validate(response.json())
    assert result.model == model
    assert [entry.index for entry in result.data] == list(range(2 * len(pairs)))
    now = datetime.now(UTC)
    chunks = [
        VectorDocument(
            vector_document_id=f"{unique_id}_{index}", namespace_id=ns_name,
            company_id=rag_company_id, document_id=unique_id, content=passage,
            embedding=result.data[2 * index + 1].embedding, embedding_model=model,
            chunk_index=index, total_chunks=len(pairs), created_at=now, updated_at=now,
        )
        for index, (_, passage) in enumerate(pairs)
    ]
    try:
        await VectorDocument.replace_chunks(chunks)
        for index, (query, expected) in enumerate(pairs):
            hits = await VectorDocument.rows_with_similarity_by_distance_asc(
                namespace_id=ns_name, embedding_model=model, query_embedding=result.data[2 * index].embedding,
                filter_sql="AND company_id = $4", filter_params=[rag_company_id], limit=len(pairs), limit_placeholder=5,
            )
            assert len(hits) == len(pairs)
            assert hits[0][0].content == expected and hits[0][1] > hits[1][1], (query, hits)
    finally:
        await VectorDocument.delete_by_namespace_and_document_id(ns_name, unique_id)
