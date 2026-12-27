"""Prioritize public docs during a local embedding migration. Dry run by default."""

import argparse
import asyncio

from oxyde import execute_raw

from core.ai.providers import PROVIDER_INFERENCE
from core.billing.service import COST_ORIGIN_PLATFORM, BillingService
from core.config import get_settings
from core.context import reset_context, set_context
from core.context.job_context import pick_company_billing_user
from core.db.advisory_lock import session_advisory_lock
from core.db.oxyde_runtime import close_oxyde_databases, init_oxyde_databases
from core.di.platform import billing_service
from core.docs.assistant import DOCS_RAG_NAMESPACE_ID
from core.models.context_models import Context
from core.models.identity_models import SYSTEM_COMPANY_ID, Company
from core.rag.constants import RAG_IN_PROCESS_PROVIDER_ID
from core.rag.factory import get_rag_provider
from core.rag.models import ReembedChunk, VectorDocument
from core.rag.providers.pgvector_provider import PgVectorProvider


async def migrate_docs(*, apply: bool) -> int:
    settings = get_settings()
    url = settings.database.rag_url
    if not url or settings.rag.embedding.provider != PROVIDER_INFERENCE:
        raise RuntimeError("Requires local inference and the RAG database")
    billing = billing_service.function(settings.billing)
    if not isinstance(billing, BillingService):
        raise TypeError("Invalid billing configuration")
    total = 0
    while True:
        async with session_advisory_lock(url, "rag-reembed", wait_timeout=60):
            company = await Company.get(SYSTEM_COMPANY_ID)
            if company is None:
                raise RuntimeError("System company missing")
            user = await pick_company_billing_user(company=company)
            token = set_context(Context(
                user=user, active_company=company, session_id="docs_assistant_rag_bootstrap",
                trace_id="system:docs_assistant_rag_bootstrap", channel="system",
            ))
            try:
                active = get_rag_provider(RAG_IN_PROCESS_PROVIDER_ID, billing_service=billing)
                if company.company_id != SYSTEM_COMPANY_ID or not isinstance(active, PgVectorProvider):
                    raise RuntimeError("Requires system documentation on pgvector")
                client = active.embedding_client
                if client.provider != PROVIDER_INFERENCE or client.cost_origin != COST_ORIGIN_PLATFORM:
                    raise RuntimeError("Only local platform embeddings are supported")
                rows = await execute_raw(
                    """
                    SELECT vector_document_id, namespace_id, company_id, content, xmin::text AS revision,
                           alternate_embedding_space IS NOT DISTINCT FROM $3 AS ready
                    FROM vector_documents
                    WHERE company_id = $1 AND namespace_id = $2 AND content <> ''
                      AND (embedding IS NULL OR embedding_space IS DISTINCT FROM $3)
                    ORDER BY ready, vector_document_id LIMIT $4
                    """,
                    [SYSTEM_COMPANY_ID, DOCS_RAG_NAMESPACE_ID, active.embedding_space,
                     min(client.BATCH_SIZE, settings.rag.ttl.reembed_batch_size)], using="rag",
                )
                if not rows:
                    return total
                chunks = [ReembedChunk.model_validate(row) for row in rows]
                if not apply:
                    print("next batch", len(chunks))
                    return total
                if not await billing.company_may_incur_billable_operation_charge(SYSTEM_COMPANY_ID):
                    raise RuntimeError("Billing declined operation")
                texts = [chunk.content for chunk in chunks if not chunk.ready]
                vectors = await client.generate_embeddings(texts) if texts else []
                written = await VectorDocument.stage_embeddings(
                    chunks, vectors, active.embedding_space, company_id=SYSTEM_COMPANY_ID,
                )
                if written != len(texts):
                    raise RuntimeError("Index changed concurrently, run again after synchronization")
                total += written
                print("staged", total, flush=True)
                if not texts:
                    return total
            finally:
                reset_context(token)
        await asyncio.sleep(1)


async def main(*, apply: bool) -> None:
    url = get_settings().database.shared_url
    if not url:
        raise RuntimeError("Shared database URL is required")
    await init_oxyde_databases(default_url=url, shared_url=url)
    try:
        print("written", await migrate_docs(apply=apply))
    finally:
        await close_oxyde_databases()


class _Arguments(argparse.Namespace):
    apply: bool = False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--apply", action="store_true")
    asyncio.run(main(apply=parser.parse_args(namespace=_Arguments()).apply))
