"""Чанк векторного индекса."""

from __future__ import annotations

import json
import math
from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw

from core.errors.boundary import PlatformConflictError
from core.models import StrictBaseModel
from core.models.platform_model import PlatformModel, instant_field
from core.rag.models.contracts import RAGDocument
from core.rag.models.processing_status import DocumentProcessingStatus
from core.types import JsonObject, JsonValue, require_json_object
from core.utils.time import utcnow


class ReembedChunk(StrictBaseModel):
    """Снимок строки на время вызова Router. Готовая область требует только публикации."""

    vector_document_id: str
    namespace_id: str
    company_id: str
    content: str
    revision: str
    ready: bool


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
    embedding_space: str | None = DbField(default=None, db_index=True, db_type="TEXT")
    alternate_embedding: list[float] | None = DbField(default=None, db_type="vector(1024)")
    alternate_embedding_space: str | None = DbField(default=None, db_type="TEXT")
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
        if (
            any(row.chunk_index != index or row.total_chunks != len(rows) for index, row in enumerate(rows))
            or len({row.vector_document_id for row in rows}) != len(rows)
        ):
            raise ValueError("Document requires a complete ordered set of unique chunks")
        if any((row.embedding is None) != (row.embedding_space is None) for row in rows):
            raise ValueError("A vector and its embedding space must be supplied together")
        if any(
            row.document_id != document_id or row.namespace_id != namespace_id
            or row.embedding_space != rows[0].embedding_space
            or row.company_id != rows[0].company_id or row.metadata.get("index_task_id") != task_id
            for row in rows
        ):
            raise ValueError("All chunks must belong to one document and indexing attempt")
        payload = json.dumps([
            {
                **row.model_dump(mode="json", include={
                    "vector_document_id", "document_name", "content", "chunk_index", "metadata", "created_at", "updated_at",
                }),
                "value": _vector_literal(row.embedding) if row.embedding is not None else None,
            }
            for row in rows
        ], ensure_ascii=False, allow_nan=False)
        async with DocumentProcessingStatus.index_transaction(namespace_id, document_id):
            if task_id is not None:
                if not isinstance(task_id, str) or not task_id:
                    raise ValueError("Invalid index task ID")
                attempt = await DocumentProcessingStatus.lock_attempt(document_id, task_id)
                if attempt is None or attempt.namespace_id != namespace_id:
                    raise PlatformConflictError("Index task was superseded")
            company_id = rows[0].company_id
            space = rows[0].embedding_space
            stage = False
            if company_id and space:
                await cls._lock_index(company_id, namespace_id)
                # До публикации новая запись не должна открывать часть новой версии для поиска.
                stage = bool(await execute_raw(
                    """
                    SELECT 1 FROM vector_documents
                    WHERE company_id = $1 AND namespace_id = $2 AND document_id <> $3
                      AND embedding_space IS DISTINCT FROM $4 AND content <> ''
                    LIMIT 1
                    """,
                    [company_id, namespace_id, document_id, space], using="rag",
                ))
            deleted_count = await cls.delete_by_namespace_and_document_id(namespace_id, document_id)
            _ = await execute_raw(
                """
                INSERT INTO vector_documents (
                    vector_document_id, namespace_id, company_id, document_id, document_name, content,
                    embedding, embedding_space, chunk_index, total_chunks, metadata,
                    created_at, updated_at, alternate_embedding, alternate_embedding_space
                )
                SELECT vector_document_id, $2, $3, $4, document_name, content,
                       CASE WHEN NOT $5 THEN value::vector END, CASE WHEN NOT $5 THEN $6::text END,
                       chunk_index, $7, metadata, created_at, updated_at,
                       CASE WHEN $5 THEN value::vector END, CASE WHEN $5 THEN $6::text END
                FROM jsonb_to_recordset($1::jsonb) AS chunk(
                    vector_document_id text, document_name text, content text, value text, chunk_index int,
                    metadata jsonb, created_at timestamptz, updated_at timestamptz
                )
                """,
                [payload, namespace_id, company_id, document_id, stage, space, len(rows)], using="rag",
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
            f"SELECT {_CHUNK_COLUMNS}, embedding::text AS embedding FROM vector_documents "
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
    async def stale_chunks_by_company_rank_asc(
        cls, *, limit: int, target_space: str, company_spaces: dict[str, str],
    ) -> list[ReembedChunk]:
        """Для полностью подготовленной области возвращаем один маркер, включая возврат версии."""
        if limit <= 0:
            raise ValueError("stale_chunks: limit must be positive")
        rows = await execute_raw(
            """
            WITH targets AS (
                SELECT vector_document_id, namespace_id, company_id,
                       alternate_embedding_space IS NOT DISTINCT FROM COALESCE($3::jsonb ->> company_id, $1) AS prepared
                FROM vector_documents
                WHERE (embedding IS NULL OR embedding_space IS DISTINCT FROM COALESCE($3::jsonb ->> company_id, $1))
                  AND content <> '' AND company_id <> ''
            ), pending AS (
                SELECT *, bool_and(prepared) OVER (PARTITION BY company_id, namespace_id) AS ready,
                       row_number() OVER (PARTITION BY company_id, namespace_id ORDER BY vector_document_id) AS position
                FROM targets
            ), ranked AS (
                SELECT *, row_number() OVER (PARTITION BY company_id ORDER BY vector_document_id) AS company_rank
                FROM pending WHERE NOT prepared OR (ready AND position = 1)
            ), batch AS MATERIALIZED (
                SELECT vector_document_id, company_rank, company_id, ready
                FROM ranked ORDER BY company_rank, company_id, vector_document_id LIMIT $2
            )
            SELECT v.vector_document_id, v.namespace_id, v.company_id, v.content,
                   v.xmin::text AS revision, b.ready
            FROM batch b JOIN vector_documents v USING (vector_document_id)
            ORDER BY b.company_rank, b.company_id, b.vector_document_id
            """,
            [target_space, limit, json.dumps(company_spaces)], using="rag",
        )
        return [ReembedChunk.model_validate(row) for row in rows]

    @staticmethod
    async def _lock_index(company_id: str, namespace_id: str) -> None:
        """Отдельное от двухключевой блокировки документа пространство advisory locks."""
        _ = await execute_raw(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
            [json.dumps([company_id, namespace_id])], using="rag",
        )

    @classmethod
    async def stage_embeddings(
        cls, chunks: list[ReembedChunk], embeddings: list[list[float]], target_space: str,
        *, company_id: str,
    ) -> int:
        """Сверяем версию после Router и публикуем только полностью готовые области."""
        if not target_space.strip() or not company_id:
            raise ValueError("Company and embedding model are required")
        if any(chunk.company_id != company_id for chunk in chunks):
            raise ValueError("Embedding batch crosses company boundaries")
        work = [chunk for chunk in chunks if not chunk.ready]
        if len(work) != len(embeddings):
            raise ValueError("Incomplete embedding batch")
        if not chunks:
            return 0
        if len({chunk.vector_document_id for chunk in chunks}) != len(chunks):
            raise ValueError("Duplicate chunk in embedding batch")
        vectors = iter(embeddings)
        payload = json.dumps([
            {**chunk.model_dump(), "value": None if chunk.ready else _vector_literal(next(vectors))}
            for chunk in chunks
        ], ensure_ascii=False)
        staged = 0
        async with atomic(using="rag"):
            for namespace_id in sorted({chunk.namespace_id for chunk in chunks}):
                await cls._lock_index(company_id, namespace_id)
            # Устаревший ответ не вправе даже опубликовать векторы более позднего запуска.
            rows = await execute_raw(
                """
                WITH batch AS (
                    SELECT * FROM jsonb_to_recordset($1::jsonb) AS entry(
                        vector_document_id text, namespace_id text, content text,
                        revision text, ready boolean, value text
                    )
                ), current_chunks AS MATERIALIZED (
                    SELECT v.vector_document_id, v.namespace_id, b.value, b.ready
                    FROM batch b JOIN vector_documents v USING (vector_document_id, namespace_id)
                    WHERE v.company_id = $2 AND v.content = b.content AND v.xmin::text = b.revision
                      AND (v.embedding IS NULL OR v.embedding_space IS DISTINCT FROM $3)
                      AND (v.alternate_embedding_space IS NOT DISTINCT FROM $3) = b.ready
                ), written AS (
                    UPDATE vector_documents v
                    SET alternate_embedding = c.value::vector, alternate_embedding_space = $3
                    FROM current_chunks c
                    WHERE v.vector_document_id = c.vector_document_id AND NOT c.ready
                    RETURNING v.namespace_id
                )
                SELECT namespace_id, count(*)::int AS staged FROM written GROUP BY namespace_id
                UNION ALL
                SELECT namespace_id, 0 FROM current_chunks WHERE ready
                """,
                [payload, company_id, target_space], using="rag",
            )
            for row in rows:
                result = require_json_object(row, "staged embeddings")
                scope = result["namespace_id"]
                count = result["staged"]
                if not isinstance(scope, str) or not isinstance(count, int):
                    raise TypeError("Invalid embedding publication scope")
                staged += count
                await cls._publish_ready_index(company_id, scope, target_space)
        return staged

    @staticmethod
    async def _publish_ready_index(company_id: str, namespace_id: str, space: str) -> None:
        # Одна смена видимости по MVCC. Предыдущий вектор остаётся до следующей подготовки.
        _ = await execute_raw(
            """
            UPDATE vector_documents
            SET embedding = alternate_embedding, embedding_space = $3, updated_at = $4,
                alternate_embedding = CASE WHEN embedding_space IS NOT NULL THEN embedding END,
                alternate_embedding_space = CASE WHEN embedding IS NOT NULL THEN embedding_space END
            WHERE company_id = $1 AND namespace_id = $2 AND alternate_embedding_space = $3
              AND NOT EXISTS (
                  SELECT 1 FROM vector_documents
                  WHERE company_id = $1 AND namespace_id = $2 AND content <> ''
                    AND (embedding IS NULL OR embedding_space IS DISTINCT FROM $3)
                    AND alternate_embedding_space IS DISTINCT FROM $3
              )
            """,
            [company_id, namespace_id, space, utcnow()], using="rag",
        )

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
    async def search_candidates_by_rank_asc(
        cls,
        *,
        namespace_id: str,
        embedding_space: str,
        query_embedding: list[float] | None,
        query: str,
        lexical_config: str,
        headline_options: str,
        filter_sql: str,
        filter_params: list[str | int | float | bool | datetime | None],
        per_channel: int,
        lexical_during_rebuild: bool = False,
    ) -> tuple[list[str], list[str], dict[str, VectorDocument], dict[str, str]]:
        """Один снимок для обеих выдач, содержимого и подсветки. Векторы остаются в PostgreSQL."""
        limit = 7 + len(filter_params)
        async with atomic(using="rag"):
            if query_embedding is not None:
                await cls._configure_vector_scan()
            rows = await execute_raw(
                f"""
                WITH scoped AS NOT MATERIALIZED (
                    SELECT * FROM vector_documents
                    WHERE namespace_id = $2 {filter_sql}
                ), visible AS NOT MATERIALIZED (
                    SELECT * FROM scoped WHERE embedding_space = $3
                ), nearest AS MATERIALIZED (
                    SELECT vector_document_id, embedding <=> $1::vector AS distance
                    FROM visible WHERE $1::vector IS NOT NULL AND embedding IS NOT NULL
                    ORDER BY embedding <=> $1::vector LIMIT ${limit}
                ), matching AS MATERIALIZED (
                    SELECT vector_document_id,
                           ts_rank_cd(content_tsv, websearch_to_tsquery($4::regconfig, $5)) AS relevance
                    FROM scoped
                    WHERE content_tsv @@ websearch_to_tsquery($4::regconfig, $5)
                      AND (embedding_space = $3 OR (
                          ${limit + 1}::boolean AND embedding_space IS NOT NULL AND embedding IS NOT NULL
                          AND NOT EXISTS (SELECT 1 FROM visible)
                          AND EXISTS (SELECT 1 FROM scoped WHERE alternate_embedding_space = $3)
                      ))
                    ORDER BY relevance DESC, vector_document_id LIMIT ${limit}
                ), ranks AS (
                    SELECT vector_document_id, row_number() OVER (ORDER BY distance, vector_document_id) AS semantic_rank
                    FROM nearest
                ), hits AS (
                    SELECT vector_document_id, row_number() OVER (ORDER BY relevance DESC, vector_document_id) AS lexical_rank
                    FROM matching
                )
                SELECT {_CHUNK_COLUMNS}, semantic_rank, lexical_rank,
                       ts_headline($4::regconfig, content, websearch_to_tsquery($4::regconfig, $5), $6) AS headline
                FROM ranks FULL JOIN hits USING (vector_document_id)
                JOIN scoped USING (vector_document_id)
                """,
                [_vector_literal(query_embedding) if query_embedding is not None else None, namespace_id, embedding_space, lexical_config,
                 query, headline_options, *filter_params, per_channel, lexical_during_rebuild],
                using="rag",
            )
        semantic: list[tuple[int, str]] = []
        lexical: list[tuple[int, str]] = []
        documents: dict[str, VectorDocument] = {}
        headlines: dict[str, str] = {}
        for row in rows:
            parsed = dict(require_json_object(row, "ranked_hit"))
            semantic_rank = parsed.pop("semantic_rank")
            lexical_rank = parsed.pop("lexical_rank")
            headline = parsed.pop("headline")
            document = _chunk_from_row(parsed)
            chunk_id = document.vector_document_id
            documents[chunk_id] = document
            if isinstance(semantic_rank, int):
                semantic.append((semantic_rank, chunk_id))
            if isinstance(lexical_rank, int):
                lexical.append((lexical_rank, chunk_id))
            if isinstance(headline, str) and headline.strip():
                headlines[chunk_id] = headline.strip()
        return (
            [key for _, key in sorted(semantic)], [key for _, key in sorted(lexical)],
            documents, headlines,
        )

    @classmethod
    async def rows_with_similarity_by_distance_asc(
        cls,
        *,
        namespace_id: str,
        embedding_space: str,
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
                  AND embedding_space = $3
                  {filter_sql}
                ORDER BY embedding <=> $1::vector
                LIMIT ${limit_placeholder}
                """,
                [
                    _vector_literal(query_embedding),
                    namespace_id,
                    embedding_space,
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


def _vector_literal(values: list[float]) -> str:
    if len(values) != 1024 or not all(math.isfinite(item) for item in values) or not any(values):
        raise ValueError("Cosine search requires a finite nonzero vector of dimension 1024")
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
    "embedding_space, chunk_index, total_chunks, "
    "metadata, created_at, updated_at"
)
