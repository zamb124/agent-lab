"""Чанк векторного индекса."""

from __future__ import annotations

import json
from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw

from core.errors.boundary import PlatformConflictError
from core.logging import get_logger
from core.models.platform_model import PlatformModel, instant_field
from core.rag.models.contracts import RAGDocument
from core.rag.models.processing_status import DocumentProcessingStatus
from core.types import JsonObject, JsonValue, require_json_object
from core.utils.time import utcnow

logger = get_logger(__name__)

_STATUS_KEYS = ("pending", "processing", "completed", "failed")


class VectorDocument(PlatformModel):
    """Чанк семантического индекса. Таблица ``vector_documents``.

    ``content_tsv`` — generated-колонка ``tsvector`` и в INSERT не пишется.
    ``embedding`` — ``vector(1024)``. Поиск по косинусу и FTS идёт сырым SQL.
    """

    __database_alias__: ClassVar[str | None] = "rag"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "vector_documents"
        indexes: list[Index] = [
            Index(["namespace_id", "company_id"]),
        ]

    vector_document_id: str = DbField(db_pk=True, max_length=100)
    namespace_id: str = DbField(db_index=True, max_length=255)
    document_id: str = DbField(db_index=True, max_length=255)
    content: str = DbField(db_type="TEXT")
    created_at: datetime = instant_field()
    updated_at: datetime = instant_field()
    company_id: str | None = DbField(default=None, db_index=True, max_length=100)
    document_name: str | None = DbField(default=None, max_length=500)
    embedding: list[float] | None = DbField(default=None, db_type="vector(1024)")
    embedding_model: str | None = DbField(default=None, db_index=True, max_length=255)
    chunk_index: int = DbField(default=0)
    total_chunks: int = DbField(default=1)
    metadata: JsonObject = DbField(default_factory=dict, db_type="JSONB")
    content_tsv: str | None = DbField(default=None, db_type="tsvector")

    @classmethod
    async def count_rows_for_namespace(cls, namespace_id: str) -> int:
        """Число строк чанков в namespace, не разных document_id."""
        return await cls.objects.filter(namespace_id=namespace_id).count()

    @classmethod
    async def chunk_counts_by_namespace(cls) -> list[tuple[str, int]]:
        """Число строк чанков по namespace_id. Порядка нет."""
        rows = await execute_raw(
            """
            SELECT namespace_id, COUNT(*)::int AS chunk_count
            FROM vector_documents
            GROUP BY namespace_id
            """,
            using="rag",
        )
        counts: list[tuple[str, int]] = []
        for row in rows:
            parsed = require_json_object(row, "rag_namespace")
            namespace_id = parsed["namespace_id"]
            chunk_count = parsed["chunk_count"]
            if not isinstance(namespace_id, str):
                raise TypeError("vector_documents.namespace_id must be a string")
            if isinstance(chunk_count, bool) or not isinstance(chunk_count, int):
                raise TypeError("namespace chunk count must be an integer")
            counts.append((namespace_id, chunk_count))
        return counts

    @classmethod
    async def delete_by_namespace(cls, namespace_id: str) -> int:
        """Удаляет строки namespace. Возвращает число удалённых. Нет строк — 0."""
        return await cls.objects.filter(namespace_id=namespace_id).delete(using="rag")

    @classmethod
    async def delete_by_namespace_and_document_id(cls, namespace_id: str, document_id: str) -> int:
        """Удаляет чанки пары namespace_id и document_id. Возвращает число удалённых строк. Нет строк — 0."""
        return await cls.objects.filter(
            namespace_id=namespace_id,
            document_id=document_id,
        ).delete(using="rag")

    @classmethod
    async def replace_chunks(cls, rows: list[Self]) -> int:
        """Удаляет чанки namespace_id и document_id первой строки, затем вставляет все rows. Возвращает число удалённых, не вставленных. Пустой список — ValueError."""
        if len(rows) == 0:
            raise ValueError("replace_chunks requires at least one chunk")
        namespace_id = rows[0].namespace_id
        document_id = rows[0].document_id
        task_id = rows[0].metadata.get("index_task_id")
        if any(
            row.document_id != document_id or row.namespace_id != namespace_id
            or row.company_id != rows[0].company_id or row.metadata.get("index_task_id") != task_id
            for row in rows
        ):
            raise ValueError("All chunks must belong to one document and indexing attempt")
        async with DocumentProcessingStatus.index_transaction(namespace_id, document_id):
            if task_id is not None:
                if not isinstance(task_id, str) or not task_id:
                    raise ValueError("Invalid index task ID")
                attempt = await DocumentProcessingStatus.lock_attempt(document_id, task_id)
                if attempt is None or attempt.namespace_id != namespace_id:
                    raise PlatformConflictError("Index task was superseded")
            deleted_count = await cls.delete_by_namespace_and_document_id(namespace_id, document_id)
            for row in rows:
                embedding = None if row.embedding is None else _vector_literal(row.embedding)
                _ = await execute_raw(
                    """
                    INSERT INTO vector_documents (
                        vector_document_id, namespace_id, company_id, document_id, document_name, content,
                        embedding, embedding_model, chunk_index, total_chunks, metadata,
                        created_at, updated_at
                    ) VALUES (
                        $1, $2, $3, $4, $5, $6, $7::vector, $8, $9, $10, $11::jsonb, $12, $13
                    )
                    """,
                    [
                        row.vector_document_id,
                        row.namespace_id,
                        row.company_id,
                        row.document_id,
                        row.document_name,
                        row.content,
                        embedding,
                        row.embedding_model,
                        row.chunk_index,
                        row.total_chunks,
                        json.dumps(row.metadata),
                        row.created_at,
                        row.updated_at,
                    ],
                    using="rag",
                )
        return deleted_count

    @classmethod
    async def list_for_namespace_and_document_by_chunk_index_asc(
        cls,
        namespace_id: str,
        document_id: str,
        *,
        limit: int | None = None,
    ) -> list[VectorDocument]:
        """Чанки пары namespace_id и document_id, ORDER BY chunk_index ASC. limit None не ограничивает. Нет строк — []."""
        sql = (
            f"SELECT {_CHUNK_COLUMNS} FROM vector_documents "
            "WHERE namespace_id = $1 AND document_id = $2 ORDER BY chunk_index ASC"
        )
        params: list[str | int] = [namespace_id, document_id]
        if limit is not None:
            sql = f"{sql} LIMIT $3"
            params.append(limit)
        rows = await execute_raw(sql, params, using="rag")
        return [_chunk_from_row(row) for row in rows]

    @classmethod
    async def summaries_by_document_id_asc(
        cls, namespace_id: str, *, after: str | None, filter_sql: str,
        filter_params: list[str | int | float | bool | datetime | None], limit: int,
    ) -> list[RAGDocument]:
        cursor = len(filter_params) + 2
        rows = await execute_raw(
            f"""
            SELECT DISTINCT ON (document_id) document_id, namespace_id AS namespace,
                   COALESCE(document_name, '') AS name, 'completed' AS status,
                   to_json(created_at) #>> '{{}}' AS created_at, total_chunks AS chunks_count,
                   metadata - ARRAY['document_id','document_name','chunk_index','total_chunks'] AS metadata
            FROM vector_documents
            WHERE namespace_id = $1{filter_sql}
              AND (${cursor}::text IS NULL OR document_id > ${cursor})
            ORDER BY document_id, chunk_index
            LIMIT ${cursor + 1}
            """,
            [namespace_id, *filter_params, after, limit], using="rag",
        )
        return [RAGDocument.model_validate(row) for row in rows]

    @classmethod
    async def chunk_and_null_count_rows(
        cls,
        keys: list[tuple[str, str, str]],
    ) -> list[tuple[str, str, str, int, int]]:
        """Строки (namespace_id, document_id, company_id, chunk_count, null_chunks). Пустые keys — []. Ключ без чанков не входит. Порядка нет. company_id не строка — строка пропускается."""
        if len(keys) == 0:
            return []
        tuple_sql: list[str] = []
        params: list[str] = []
        for namespace_id, document_id, company_id in keys:
            base = len(params)
            tuple_sql.append(f"(${base + 1}, ${base + 2}, ${base + 3})")
            params.extend([namespace_id, document_id, company_id])
        rows = await execute_raw(
            f"""
            SELECT namespace_id, document_id, company_id,
                   COUNT(*)::int AS chunk_count,
                   COALESCE(SUM(CASE WHEN embedding IS NULL THEN 1 ELSE 0 END), 0)::int AS null_chunks
            FROM vector_documents
            WHERE (namespace_id, document_id, company_id) IN ({", ".join(tuple_sql)})
            GROUP BY namespace_id, document_id, company_id
            """,
            params,
            using="rag",
        )
        counts: list[tuple[str, str, str, int, int]] = []
        for row in rows:
            parsed = require_json_object(row, "semantic_index_status")
            namespace_id = parsed["namespace_id"]
            document_id = parsed["document_id"]
            company_id = parsed["company_id"]
            chunk_count = parsed["chunk_count"]
            null_chunks = parsed["null_chunks"]
            if not isinstance(namespace_id, str) or not isinstance(document_id, str):
                raise TypeError("semantic index status ids must be strings")
            if not isinstance(company_id, str):
                continue
            if isinstance(chunk_count, bool) or not isinstance(chunk_count, int):
                raise TypeError("chunk_count must be an integer")
            if isinstance(null_chunks, bool) or not isinstance(null_chunks, int):
                raise TypeError("null_chunks must be an integer")
            counts.append((namespace_id, document_id, company_id, chunk_count, null_chunks))
        return counts

    @classmethod
    async def stale_id_content_company_rows_by_company_rank_asc(
        cls,
        *,
        limit: int,
        target_embedding_model: str,
        company_models: dict[str, str],
    ) -> list[tuple[str, str, str]]:
        """Строки (vector_document_id, content, company_id) для перевекторизации: модель пустая или не target, content непустой. ORDER BY company_rank ASC, company_id ASC, vector_document_id ASC. limit <= 0 — ValueError."""
        if limit <= 0:
            raise ValueError("stale_id_content_company_rows: limit must be positive")
        rows = await execute_raw(
            """
            SELECT vector_document_id, content, company_id
            FROM (
                SELECT vector_document_id, content, company_id,
                       row_number() OVER (PARTITION BY company_id ORDER BY vector_document_id ASC) AS company_rank
                FROM vector_documents
                WHERE embedding_model IS DISTINCT FROM COALESCE($3::jsonb ->> company_id, $1)
                  AND content IS NOT NULL
                  AND content <> ''
                  AND company_id IS NOT NULL
                  AND company_id <> ''
            ) ranked
            ORDER BY company_rank ASC, company_id ASC, vector_document_id ASC
            LIMIT $2
            """,
            [target_embedding_model, limit, json.dumps(company_models)],
            using="rag",
        )
        stale_chunks: list[tuple[str, str, str]] = []
        for row in rows:
            parsed = require_json_object(row, "stale_chunk")
            chunk_id = parsed["vector_document_id"]
            content = parsed["content"]
            company_id = parsed["company_id"]
            if not isinstance(chunk_id, str) or not isinstance(content, str) or not isinstance(company_id, str):
                raise TypeError("stale chunk row must contain strings")
            if company_id == "":
                raise ValueError("stale_id_content_company_rows returned row without company_id")
            stale_chunks.append((chunk_id, content, company_id))
        return stale_chunks

    @classmethod
    async def update_embedding_and_model(
        cls,
        doc_embeddings: list[tuple[str, str, list[float]]],
        target_embedding_model: str,
        *,
        company_id: str,
    ) -> int:
        """Пишет embedding, embedding_model и updated_at по vector_document_id. Пустой список — 0. Нет строки — она не входит в число."""
        if len(doc_embeddings) == 0:
            return 0
        updated = 0
        now = utcnow()
        async with atomic(using="rag"):
            for chunk_id, content, embedding in doc_embeddings:
                rows = await execute_raw(
                    """
                    UPDATE vector_documents
                    SET embedding = $2::vector, embedding_model = $3, updated_at = $4
                    WHERE vector_document_id = $1 AND company_id = $5 AND content = $6
                      AND embedding_model IS DISTINCT FROM $3
                    RETURNING vector_document_id
                    """,
                    [chunk_id, _vector_literal(embedding), target_embedding_model, now, company_id, content],
                    using="rag",
                )
                updated += len(rows)
        return updated

    @classmethod
    async def delete_without_company_id_by_id_asc(cls, *, limit: int) -> int:
        """Удаляет строки с пустым company_id, ORDER BY vector_document_id ASC, не больше limit. Возвращает число выбранных строк. Нет строк — 0. limit <= 0 — ValueError."""
        if limit <= 0:
            raise ValueError("delete_without_company_id: limit must be positive")
        async with atomic(using="rag"):
            rows = await execute_raw(
                """
                SELECT vector_document_id
                FROM vector_documents
                WHERE company_id IS NULL OR company_id = ''
                ORDER BY vector_document_id ASC
                LIMIT $1
                """,
                [limit],
                using="rag",
            )
            chunk_ids: list[str] = []
            for row in rows:
                parsed = require_json_object(row, "orphan_chunk")
                chunk_id = parsed["vector_document_id"]
                if not isinstance(chunk_id, str):
                    raise TypeError("vector_documents.vector_document_id must be a string")
                chunk_ids.append(chunk_id)
            if len(chunk_ids) == 0:
                return 0
            placeholders = ", ".join(f"${index}" for index in range(1, len(chunk_ids) + 1))
            _ = await execute_raw(
                f"DELETE FROM vector_documents WHERE vector_document_id IN ({placeholders})",
                chunk_ids,
                using="rag",
            )
        return len(chunk_ids)

    @classmethod
    async def _configure_vector_scan(cls) -> None:
        """Настройки действуют только в транзакции поиска и не попадают в пул соединений."""
        _ = await execute_raw(
            """
            SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true) AS scan_mode,
                   set_config('hnsw.ef_search', '128', true) AS candidate_count
            """,
            using="rag",
        )

    @classmethod
    async def semantic_by_distance_and_lexical_by_ts_rank_desc_chunk_ids(
        cls,
        *,
        namespace_id: str,
        embedding_model: str,
        query_embedding: list[float],
        query: str,
        lexical_config: str,
        semantic_filter_sql: str,
        semantic_params: list[str | int | float | bool | datetime | None],
        semantic_limit_placeholder: int,
        lexical_filter_sql: str,
        lexical_params: list[str | int | float | bool | datetime | None],
        lexical_limit_placeholder: int,
        per_channel: int,
    ) -> tuple[list[str], list[str]]:
        """Два списка vector_document_id: семантический по расстоянию embedding и лексический по ts_rank_cd DESC. Каждый не длиннее per_channel."""
        async with atomic(using="rag"):
            await cls._configure_vector_scan()
            semantic_rows = await execute_raw(
                f"""
                SELECT vector_document_id, (1 - (embedding <=> $1::vector)) AS similarity
                FROM vector_documents
                WHERE namespace_id = $2
                  AND embedding IS NOT NULL
                  AND embedding_model = $3
                  {semantic_filter_sql}
                ORDER BY embedding <=> $1::vector
                LIMIT ${semantic_limit_placeholder}
                """,
                [
                    _vector_literal(query_embedding),
                    namespace_id,
                    embedding_model,
                    *semantic_params,
                    per_channel,
                ],
                using="rag",
            )
            lexical_rows = await execute_raw(
                f"""
                SELECT vector_document_id
                FROM vector_documents
                WHERE namespace_id = $3
                  AND content_tsv @@ websearch_to_tsquery($1::regconfig, $2)
                  {lexical_filter_sql}
                ORDER BY ts_rank_cd(content_tsv, websearch_to_tsquery($1::regconfig, $2)) DESC
                LIMIT ${lexical_limit_placeholder}
                """,
                [lexical_config, query, namespace_id, *lexical_params, per_channel],
                using="rag",
            )
        return ([_row_id(row) for row in semantic_rows], [_row_id(row) for row in lexical_rows])

    @classmethod
    async def rows_with_similarity_by_distance_asc(
        cls,
        *,
        namespace_id: str,
        embedding_model: str,
        query_embedding: list[float],
        filter_sql: str,
        filter_params: list[str | int | float | bool | datetime | None],
        limit: int,
        limit_placeholder: int,
    ) -> list[tuple[VectorDocument, float]]:
        """Пары (строка, similarity) ближайших чанков, ORDER BY embedding <=> query. filter_sql дописывается к предикату. similarity не число — TypeError."""
        async with atomic(using="rag"):
            await cls._configure_vector_scan()
            rows = await execute_raw(
                f"""
                SELECT {_CHUNK_COLUMNS}, (1 - (embedding <=> $1::vector)) AS similarity
                FROM vector_documents
                WHERE namespace_id = $2
                  AND embedding IS NOT NULL
                  AND embedding_model = $3
                  {filter_sql}
                ORDER BY embedding <=> $1::vector
                LIMIT ${limit_placeholder}
                """,
                [
                    _vector_literal(query_embedding),
                    namespace_id,
                    embedding_model,
                    *filter_params,
                    limit,
                ],
                using="rag",
            )
        hits: list[tuple[VectorDocument, float]] = []
        for row in rows:
            parsed = require_json_object(row, "semantic_hit")
            score = parsed["similarity"]
            if isinstance(score, bool) or not isinstance(score, (int, float)):
                raise TypeError("semantic similarity must be a number")
            hits.append((_chunk_from_row(row), float(score)))
        return hits

    @classmethod
    async def found_by_ids(cls, chunk_ids: list[str]) -> dict[str, VectorDocument]:
        """Найденные строки по vector_document_id. Пустой список — {}. Отсутствующие id не входят. Порядка нет. Пустой id не отклоняется."""
        if len(chunk_ids) == 0:
            return {}
        placeholders = ", ".join(f"${index}" for index in range(1, len(chunk_ids) + 1))
        rows = await execute_raw(
            f"SELECT {_CHUNK_COLUMNS} FROM vector_documents WHERE vector_document_id IN ({placeholders})",
            chunk_ids,
            using="rag",
        )
        documents = [_chunk_from_row(row) for row in rows]
        return {document.vector_document_id: document for document in documents}

    @classmethod
    async def stripped_headlines_by_id(
        cls,
        *,
        doc_ids: list[str],
        query: str,
        lexical_config: str,
        headline_options: str,
    ) -> dict[str, str]:
        """vector_document_id к ts_headline после strip. Заголовок не строка или пустой не входит. Порядка нет."""
        placeholders = ", ".join(f"${index}" for index in range(4, len(doc_ids) + 4))
        rows = await execute_raw(
            f"""
            SELECT vector_document_id, ts_headline($1::regconfig, content, websearch_to_tsquery($1::regconfig, $2), $3) AS headline
            FROM vector_documents
            WHERE vector_document_id IN ({placeholders})
            """,
            [lexical_config, query, headline_options, *doc_ids],
            using="rag",
        )
        headlines: dict[str, str] = {}
        for row in rows:
            parsed = require_json_object(row, "lexical_headline")
            chunk_id = parsed["vector_document_id"]
            headline = parsed["headline"]
            if not isinstance(chunk_id, str):
                raise TypeError("vector_documents.vector_document_id must be a string")
            if not isinstance(headline, str):
                continue
            normalized = headline.strip()
            if normalized != "":
                headlines[chunk_id] = normalized
        return headlines


def _row_id(row: JsonValue) -> str:
    parsed = require_json_object(row, "vector_document_id")
    chunk_id = parsed["vector_document_id"]
    if not isinstance(chunk_id, str):
        raise TypeError("vector_documents.vector_document_id must be a string")
    return chunk_id


def _vector_literal(values: list[float]) -> str:
    return "[" + ",".join(str(item) for item in values) + "]"


def _parse_vector(value: str) -> list[float]:
    body = value.strip()
    if body.startswith("[") and body.endswith("]"):
        body = body[1:-1]
    if body == "":
        return []
    return [float(item) for item in body.split(",")]


def _chunk_from_row(row: JsonValue) -> VectorDocument:
    parsed = dict(require_json_object(row, "vector_document"))
    embedding = parsed.get("embedding")
    if isinstance(embedding, str):
        parsed["embedding"] = _parse_vector(embedding)
    _ = parsed.pop("similarity", None)
    return VectorDocument.model_validate(parsed)


_CHUNK_COLUMNS = (
    "vector_document_id, namespace_id, company_id, document_id, document_name, content, "
    "embedding::text AS embedding, embedding_model, chunk_index, total_chunks, "
    "metadata, created_at, updated_at"
)
