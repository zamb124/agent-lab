"""Стартовые страницы существующих компаний. Запуск с --dry-run только показывает план."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import AsyncIterator

from apps.wiki.config import WikiSettings
from apps.wiki.di import WikiDi
from apps.wiki.realtime.operations import WikiCompanyInitPayload, op_wiki_company_init
from core.app.factory import prepare_service_settings
from core.context import reset_context, set_context
from core.context.job_context import build_job_context, pick_company_billing_user
from core.di import open_di
from core.di.kit import ProcessIdentity
from core.di.platform_redis import bind_platform_redis_stores
from core.di.platform_tokens import bind_token_services
from core.logging import get_logger
from core.models.i18n_models import Language
from core.models.identity_models import Company

logger = get_logger(__name__)


async def _companies(company_id: str | None) -> AsyncIterator[Company]:
    if company_id is not None:
        company = await Company.get(company_id)
        if company is None:
            raise ValueError(f"Company {company_id!r} not found")
        yield company
        return

    offset = 0
    while True:
        page = await Company.page_named_after_system_by_name_and_company_id_asc(limit=250, offset=offset)
        for company in page.items:
            yield company
        offset += len(page.items)
        if not page.items or offset >= page.total:
            return


async def backfill_company(company: Company, *, di: WikiDi, language: Language, dry_run: bool) -> bool:
    """Пропускаем текущую регистрацию. Под блокировкой операция ещё раз проверит план."""
    if company.status != "active" or company.metadata.get("initialization_status") in ("pending", "in_progress"):
        return False
    company_id = company.company_id
    pages = await di.wiki_service.pending_starter_pages(company_id, "default", company.name, language)
    if not pages:
        return False
    owner = await pick_company_billing_user(company=company)
    trace_id = f"wiki:backfill:{company_id}"
    context = build_job_context(
        company=company, user=owner, host="wiki-job.local", trace_id=trace_id, session_id=trace_id, channel="wiki"
    )
    if dry_run:
        logger.info("wiki.backfill.planned", company_id=company_id, pages=len(pages))
        return True
    token = set_context(context)
    try:
        await op_wiki_company_init(
            WikiCompanyInitPayload(company_id=company_id, language=language), user=context.user, di=di
        )
    finally:
        reset_context(token)
    logger.info("wiki.backfill.processed", company_id=company_id)
    return True


class _Args(argparse.Namespace):
    company: str | None = None
    language: Language = Language.RU
    dry_run: bool = False


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--company", help="Только указанная компания, по умолчанию все")
    _ = parser.add_argument("--language", type=Language, choices=list(Language), default=Language.RU)
    _ = parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(namespace=_Args())
    settings, _, files_segment = prepare_service_settings("wiki", WikiSettings, documentation_gateway_prefix=None)
    async with open_di(
        WikiDi,
        settings=settings,
        identity=ProcessIdentity(service_name="wiki", files_route_segment=files_segment),
        database="wiki_url",
        lifecycle=(bind_platform_redis_stores, bind_token_services),
    ) as di:
        processed = skipped = failed = 0
        async for company in _companies(args.company):
            try:
                if await backfill_company(company, di=di, language=args.language, dry_run=args.dry_run):
                    processed += 1
                else:
                    skipped += 1
            except Exception:
                failed += 1
                logger.exception("wiki.backfill.failed", company_id=company.company_id)
        logger.info("wiki.backfill.done", dry_run=args.dry_run, processed=processed, skipped=skipped, failed=failed)
        return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
