"""Real Inference weights and the production pgvector search, through the active Router deployment."""

from datetime import UTC, datetime
from uuid import uuid4

from core.ai.inference import invoke
from core.ai.retrieval_contracts import OpenAIEmbeddingsResponseBody
from core.models.embedding_space import EmbeddingSpace
from core.rag.models import VectorDocument


async def assert_semantic_paraphrases(model: str, company_id: str) -> str:
    unique_id = uuid4().hex
    ns_name = f"semantic_{unique_id}"
    pairs = [
        ("Когда вернут деньги за товар?", "Срок возмещения покупателю уплаченной суммы составляет десять дней."),
        ("Как расторгнуть договор?", "Прекращение соглашения возможно по взаимному согласию сторон."),
        ("Где находится склад?", "Адрес помещения для хранения продукции — улица Лесная, дом пять."),
    ]
    response = await invoke(
        "embeddings", {"model": model, "input": [value for pair in pairs for value in pair]}, timeout=90,
    )
    assert response.status_code == 200, response.text
    result = OpenAIEmbeddingsResponseBody.model_validate(response.json())
    assert result.model == model
    assert [entry.index for entry in result.data] == list(range(2 * len(pairs)))
    now = datetime.now(UTC)
    space = EmbeddingSpace(provider="inference", model=model, dimension=len(result.data[0].embedding)).space_id
    chunks = [
        VectorDocument(
            vector_document_id=f"{unique_id}_{index}", namespace_id=ns_name,
            company_id=company_id, document_id=unique_id, content=passage,
            embedding=result.data[2 * index + 1].embedding, embedding_space=space,
            chunk_index=index, total_chunks=len(pairs), created_at=now, updated_at=now,
        )
        for index, (_, passage) in enumerate(pairs)
    ]
    try:
        await VectorDocument.replace_chunks(chunks)
        for index, (query, expected) in enumerate(pairs):
            hits = await VectorDocument.rows_with_similarity_by_distance_asc(
                namespace_id=ns_name, embedding_space=space, query_embedding=result.data[2 * index].embedding,
                filter_sql="AND company_id = $4", filter_params=[company_id], limit=len(pairs), limit_placeholder=5,
            )
            assert len(hits) == len(pairs)
            assert hits[0][0].content == expected and hits[0][1] > hits[1][1], (query, hits)
    finally:
        await VectorDocument.delete_by_namespace_and_document_id(ns_name, unique_id)
    return response.headers["x-linnex-attempt"]
