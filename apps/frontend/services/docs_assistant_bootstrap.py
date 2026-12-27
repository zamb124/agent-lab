"""Bootstrap при старте публичного documentation assistant."""

from __future__ import annotations

import asyncio
from pathlib import Path

from core.clients.rag_client import RagClient
from core.clients.service_client import ServiceClientError
from core.context import clear_context, set_context
from core.docs.assistant import (
    DOCS_ASSISTANT_BRANCH_ID,
    DOCS_ASSISTANT_EMBED_ID,
    DOCS_ASSISTANT_FLOW_ID,
    DOCS_RAG_NAMESPACE_DESCRIPTION,
    DOCS_RAG_NAMESPACE_ID,
    DocsPage,
    docs_build_hash,
    load_llms_full_pages,
)
from core.identity.system_bootstrap import ensure_system_company_exists
from core.logging import get_logger
from core.models.context_models import Context
from core.models.embed_models import EmbedConfig, EmbedStatus
from core.models.i18n_models import Language
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, User
from core.types import JsonObject
from core.utils.background import run_with_log_context
from core.utils.time import utcnow

logger = get_logger(__name__)

_bootstrap_task: asyncio.Task[None] | None = None


def _docs_corpus_paths(project_root: Path) -> dict[str, Path]:
    dist = project_root / "documentation-dist"
    build = project_root / "build"
    ru_dist = dist / "llms-full.txt"
    en_dist = dist / "en" / "llms-full.txt"
    return {
        "ru": ru_dist if ru_dist.is_file() else build / "documentation-ru" / "llms-full.txt",
        "en": en_dist if en_dist.is_file() else build / "documentation-en" / "llms-full.txt",
    }


def load_docs_assistant_pages(project_root: Path) -> list[DocsPage]:
    return load_llms_full_pages(_docs_corpus_paths(project_root))


def _system_user() -> User:
    return User(
        user_id="system",
        name="System",
        groups=["admin"],
        companies={SYSTEM_COMPANY_ID: ["admin"]},
        active_company_id=SYSTEM_COMPANY_ID,
        emails=["system@linnex.local"],
    )


async def _set_system_context(*, session_id: str) -> Company:
    company = await ensure_system_company_exists(
    )
    _ = set_context(
        Context(
            user=_system_user(),
            active_company=company,
            session_id=session_id,
            channel="system",
            language=Language.RU,
            trace_id=f"system:{session_id}",
        )
    )
    return company


async def ensure_docs_assistant_embed_config() -> EmbedConfig:
    """Создаёт или обновляет фиксированный public docs assistant embed в company system."""
    _ = await _set_system_context(session_id="docs_assistant_embed_bootstrap")
    try:
        previous = await EmbedConfig.get(DOCS_ASSISTANT_EMBED_ID)
        now = utcnow()
        config = EmbedConfig(
            embed_id=DOCS_ASSISTANT_EMBED_ID,
            company_id=SYSTEM_COMPANY_ID,
            name="Documentation Assistant",
            flow_id=DOCS_ASSISTANT_FLOW_ID,
            branch_id=DOCS_ASSISTANT_BRANCH_ID,
            allowed_origins=[],
            status=EmbedStatus.ACTIVE,
            theme="auto",
            position="bottom-right",
            show_launcher=False,
            primary_color="#99A6F9",
            assistant_title="Ask AI",
            interface_locale="auto",
            placeholder="Спросите по документации...",
            branding=True,
            landing_visible=False,
            guest_max_user_messages=20,
            usage_count=previous.usage_count if previous is not None else 0,
            last_used_at=previous.last_used_at if previous is not None else None,
            created_at=previous.created_at if previous is not None else now,
            created_by=(
                previous.created_by
                if previous is not None
                else "apps.frontend.services.docs_assistant_bootstrap"
            ),
            updated_at=now,
        )
        _ = await EmbedConfig.set(config)
        logger.info(
            "docs_assistant_embed_upserted",
            embed_id=config.embed_id,
            flow_id=config.flow_id,
            branch_id=config.branch_id,
        )
        return config
    finally:
        clear_context()


def _indexed_content_hash(metadata: JsonObject) -> str | None:
    content_hash = metadata.get("content_hash")
    if isinstance(content_hash, str) and content_hash.strip() != "":
        return content_hash
    return None


async def sync_docs_rag_index(client: RagClient, pages: list[DocsPage]) -> None:
    _ = await _set_system_context(session_id="docs_assistant_rag_bootstrap")
    try:
        _ = await client.create_namespace(
            DOCS_RAG_NAMESPACE_ID,
            description=DOCS_RAG_NAMESPACE_DESCRIPTION,
        )
        build_hash = docs_build_hash(pages)
        documents = await client.list_documents(DOCS_RAG_NAMESPACE_ID)
        indexed_hashes = {
            document.document_id: content_hash
            for document in documents
            if (content_hash := _indexed_content_hash(document.metadata)) is not None
        }
        current_ids = {page.document_id for page in pages}
        removed_ids = sorted(set(indexed_hashes) - current_ids)
        indexed_count = 0
        skipped_count = 0
        for page in pages:
            previous_hash = indexed_hashes.get(page.document_id)
            if previous_hash == page.content_hash:
                skipped_count += 1
                continue
            # RAG replaces chunks atomically after embedding. Keep the prior page on failure.
            _ = await client.ingest_text(
                DOCS_RAG_NAMESPACE_ID,
                page.text_for_rag,
                document_name=page.title,
                metadata=page.metadata(build_hash=build_hash),
                document_id=page.document_id,
            )
            indexed_count += 1

        for document_id in removed_ids:
            try:
                _ = await client.delete_namespace_document(DOCS_RAG_NAMESPACE_ID, document_id)
            except ServiceClientError as exc:
                if exc.status_code != 404:
                    raise

        logger.info(
            "docs_assistant_rag_synced",
            namespace_id=DOCS_RAG_NAMESPACE_ID,
            pages=len(pages),
            indexed=indexed_count,
            skipped=skipped_count,
            removed=len(removed_ids),
        )
    finally:
        clear_context()


async def ensure_docs_assistant_ready(
    *,
    rag_client: RagClient,
    project_root: Path,
) -> None:
    _ = await ensure_docs_assistant_embed_config()
    pages = load_docs_assistant_pages(project_root)
    if not pages:
        logger.warning(
            "docs_assistant_rag_skip_no_corpus",
            project_root=str(project_root),
        )
        return
    try:
        # On rollout RAG and its model can become ready after frontend. Re-read
        # hashes each time so completed pages are never billed again on resume.
        delays = iter((2, 5, 10, 20, 30, 60, 60, 60))
        while True:
            try:
                await sync_docs_rag_index(rag_client, pages)
                return
            except ServiceClientError as exc:
                delay = next(delays, None)
                if delay is None or exc.status_code not in (None, 502, 503, 504):
                    raise
                logger.warning("docs_assistant_rag_waiting", status=exc.status_code, retry_in=delay)
                await asyncio.sleep(delay)
    except Exception:
        logger.exception("docs_assistant_rag_sync_failed")


def schedule_docs_assistant_bootstrap(
    *,
    rag_client: RagClient,
    project_root: Path,
) -> None:
    global _bootstrap_task
    _bootstrap_task = run_with_log_context(
        ensure_docs_assistant_ready(rag_client=rag_client, project_root=project_root),
        name="frontend.docs_assistant_bootstrap",
        background_kind="startup",
    )
