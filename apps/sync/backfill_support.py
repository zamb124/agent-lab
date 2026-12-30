"""Backfill support-каналов для существующих компаний (sync.mdc).

Идемпотентен: `ensure_support_channel` доводит строку канала, FGA и
каскадные гранты до целевого состояния. Запуск: `uv run python -m apps.sync.backfill_support`.
"""

from __future__ import annotations

import argparse
import asyncio

from apps.sync.di import SyncDi
from apps.sync.services.support_audit import SupportAudit
from core.config import get_settings
from core.di import open_di
from core.di.kit import ProcessIdentity
from core.files.urls import resolve_files_route_segment
from core.logging import get_logger
from core.models.identity_models import SYSTEM_COMPANY_ID, Company
from core.worktracker.models import WorkQueue

logger = get_logger(__name__)


async def backfill_support_channels(
    *, limit: int | None = None, after: str = "", dry_run: bool = False, verify: bool = False,
) -> int:
    """Сверяет и восстанавливает каналы. При конфликтах не выбирает победителя."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be >= 1")
    if verify and (limit is not None or after):
        raise ValueError("Verification requires the full inventory")
    dry_run = dry_run or verify
    settings = get_settings()
    async with open_di(
        SyncDi,
        settings=settings,
        identity=ProcessIdentity(
            service_name="sync",
            files_route_segment=resolve_files_route_segment("sync"),
        ),
        database="sync_url",
    ) as di:
        queue = await WorkQueue.by_slug(SYSTEM_COMPANY_ID, WorkQueue.SUPPORT_SLUG)
        if queue is not None and queue.work_queue_id != WorkQueue.SUPPORT_ID:
            raise ValueError("Reserved queue address conflict")
        if queue is None:
            if dry_run:
                logger.warning("backfill_support.queue_missing")
            else:
                queue = await di.support_registration.ensure_queue()
        processed = 0
        findings = int(queue is None)
        while limit is None or processed < limit:
            size = 100 if limit is None else min(100, limit - processed)
            companies = await Company.list_after_by_company_id_asc(after, limit=size)
            if not companies:
                break
            for company in companies:
                cid = company.company_id
                creator_id = queue.owner_user_id if cid == SYSTEM_COMPANY_ID and queue else company.owner_user_id
                issues = await di.support_channel_service.reconcile_company(
                    cid, creator_id=creator_id, dry_run=dry_run,
                )
                if issues:
                    findings += len(issues)
                    logger.warning("backfill_support.findings", company_id=cid, issues=issues)
                processed += 1
                after = cid
            logger.info("backfill_support.checkpoint", processed=processed, after=after, dry_run=dry_run)
        if verify:
            audit = await SupportAudit.inspect()
            logger.info(
                "backfill_support.audit", access_findings=findings, issues=dict(audit.issues),
                questions=audit.questions, chat_items=audit.chat_items, mail_items=audit.mail_items,
                roots_without_question=audit.roots_without_question, oldest_unconfirmed_at=audit.oldest_unconfirmed_at,
            )
            if findings or audit.issues:
                raise ValueError("Support reconciliation required")
        return processed


class _Options(argparse.Namespace):
    limit: int | None = None
    after: str = ""
    dry_run: bool = False
    verify: bool = False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--limit", type=int)
    _ = parser.add_argument("--after", default="")
    _ = parser.add_argument("--dry-run", action="store_true")
    _ = parser.add_argument("--verify", action="store_true", help="Сверить права и обе стороны всех вопросов без записи")
    args = parser.parse_args(namespace=_Options())
    count = asyncio.run(backfill_support_channels(
        limit=args.limit, after=args.after, dry_run=args.dry_run, verify=args.verify,
    ))
    logger.info("backfill_support.done", processed=count, dry_run=args.dry_run or args.verify)


if __name__ == "__main__":
    main()
