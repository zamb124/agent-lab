"""
Оркестрация перевекторизации stale chunks `vector_documents` с группировкой по
``company_id``: единый ``execute_reembed_tick`` для NETWORKLE/RAG воркеров.

Биллинг: ``BillingService.company_may_incur_billable_operation_charge`` (без notify_user).
Контекст на каждую компанию: ``build_job_context`` + ``pick_company_billing_user``.
NULL ``company_id`` строки в reembed НЕ попадают (SQL-фильтр на стороне провайдера);
для них существует отдельный maintenance — ``rag_cleanup_orphan_company_chunks_tick``.
"""

from __future__ import annotations

from collections import defaultdict

from core.ai.company_settings import METADATA_KEY, CompanyAIProviders
from core.billing.service import COST_ORIGIN_PLATFORM, BillingService
from core.config import get_settings
from core.context import reset_context, set_context
from core.context.job_context import build_job_context, pick_company_billing_user
from core.logging import get_logger
from core.models.identity_models import Company
from core.rag.constants import RAG_IN_PROCESS_PROVIDER_ID
from core.rag.factory import get_rag_provider
from core.rag.models import RAGReembedTickResult
from core.rag.providers.pgvector_provider import PgVectorProvider

logger = get_logger(__name__)


async def execute_reembed_tick(
    *,
    channel: str,
    schedule_task_id: str,
    billing_service: BillingService,
) -> RAGReembedTickResult:
    """
    Запускает один тик перевекторизации для воркера.

    Берёт in-process pgvector-провайдер из фабрики.
    Возвращает унифицированный dict-результат для TaskIQ.
    """
    if not schedule_task_id or not schedule_task_id.strip():
        raise ValueError('execute_reembed_tick: schedule_task_id is required')
    if not channel or not channel.strip():
        raise ValueError('execute_reembed_tick: channel is required')

    settings = get_settings()
    reembed_cfg = settings.rag.ttl
    if not reembed_cfg.reembed_enabled:
        return {
            "skipped": True,
            "schedule_task_id": schedule_task_id,
            "reembedded": 0,
            "by_company_written": {},
        }

    provider_raw = get_rag_provider(
        RAG_IN_PROCESS_PROVIDER_ID, billing_service=billing_service
    )
    if not isinstance(provider_raw, PgVectorProvider):
        raise TypeError('execute_reembed_tick requires the pgvector RAG provider')
    provider = provider_raw
    target_model = provider.embedding_model_name()
    batch_size = reembed_cfg.reembed_batch_size

    reembedded, by_company_written = await _run_reembed_round(
        provider=provider,
        batch_size=batch_size,
        target_embedding_model=target_model,
        schedule_task_id=schedule_task_id,
        channel=channel,
        billing_service=billing_service,
    )

    logger.info(
        "reembed_stale.tick_done",
        schedule_task_id=schedule_task_id,
        target_embedding_model=target_model,
        batch_size=batch_size,
        reembedded=reembedded,
        channel=channel,
    )

    return {
        "skipped": False,
        "schedule_task_id": schedule_task_id,
        "target_embedding_model": target_model,
        "batch_size": batch_size,
        "reembedded": reembedded,
        "by_company_written": by_company_written,
    }


async def _run_reembed_round(
    *,
    provider: PgVectorProvider,
    batch_size: int,
    target_embedding_model: str,
    schedule_task_id: str,
    channel: str,
    billing_service: BillingService,
) -> tuple[int, dict[str, int]]:
    """Отбор по модели компании, разрешение ключа под владельцем, запись по исходному тексту."""
    if batch_size <= 0:
        raise ValueError('_run_reembed_round: batch_size must be > 0')

    overrides = await Company.embedding_model_overrides()
    rows = await provider.fetch_stale_chunks_for_reembed(
        company_models=overrides,
        limit=batch_size,
        target_embedding_model=target_embedding_model,
    )
    if not rows:
        return 0, {}

    groups: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for doc_id, content, cid in rows:
        groups[cid].append((doc_id, content))

    total_written = 0
    by_company_written: dict[str, int] = defaultdict(int)

    for cid in sorted(groups.keys()):
        slice_pairs = groups[cid]
        company = await Company.get(cid)
        if company is None:
            logger.warning(
                "reembed_stale.company_missing_skip",
                company_id=cid,
                chunk_count=len(slice_pairs),
            )
            continue

        try:
            bill_user = await pick_company_billing_user(
                company=company,
            )
        except ValueError:
            logger.error(
                "reembed_stale.billing_user_missing_skip",
                company_id=cid,
                chunk_count=len(slice_pairs),
            )
            continue

        tid = f"reembed:{schedule_task_id}:{cid}"
        ctx = build_job_context(
            company=company,
            user=bill_user,
            host="reembed_job",
            trace_id=tid,
            session_id=tid,
            channel=channel,
        )
        token = set_context(ctx)
        try:
            target = overrides.get(cid, target_embedding_model)
            try:
                override = CompanyAIProviders.from_metadata(company.metadata).embedding
                active = provider if override is None else get_rag_provider(billing_service=billing_service)
            except ValueError:
                logger.warning("reembed_stale.invalid_connection", company_id=cid)
                continue
            if not isinstance(active, PgVectorProvider) or active.embedding_model_name() != target:
                logger.info("reembed_stale.target_changed", company_id=cid)
                continue
            embedding_client = active.embedding_client
            if embedding_client.cost_origin == COST_ORIGIN_PLATFORM and not (
                await billing_service.company_may_incur_billable_operation_charge(cid)
            ):
                logger.info("reembed_stale.skipped_low_balance", company_id=cid, chunk_count=len(slice_pairs))
                continue
            embeddings = await embedding_client.generate_embeddings(
                [p[1] for p in slice_pairs]
            )
            if len(embeddings) != len(slice_pairs):
                raise ValueError(
                    f"reembed_stale: embedding batch size {len(embeddings)} "
                    + f"does not match chunk count {len(slice_pairs)}",
                )
            current = await Company.get(cid)
            if current is None or current.metadata.get(METADATA_KEY) != company.metadata.get(METADATA_KEY):
                logger.info("reembed_stale.connection_changed", company_id=cid)
                continue
            doc_emb = [
                (chunk_id, text, vector)
                for (chunk_id, text), vector in zip(slice_pairs, embeddings, strict=True)
            ]
            written = await active.write_reembed_chunk_embeddings(doc_emb, target, company_id=cid)
            total_written += written
            by_company_written[cid] += written
        finally:
            reset_context(token)

    return total_written, dict(by_company_written)
