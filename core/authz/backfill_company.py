"""Backfill OpenFGA tuples from domain Company.members."""

from __future__ import annotations

import argparse
import asyncio
import sys

from core.authz.backfill_limit import parse_backfill_limit
from core.authz.company_grants import company_grant_scope
from core.authz.company_sync import company_role_tuples, sync_company_member_roles
from core.authz.factory import build_authz_service
from core.authz.models import AuthzObject, AuthzSubject
from core.authz.service import AuthzService
from core.authz.types import AuthzConsistency
from core.config import get_settings
from core.db.oxyde_runtime import close_oxyde_databases, init_oxyde_databases
from core.logging import get_logger
from core.models.company_grant_epoch import CompanyGrantEpoch
from core.models.identity_models import Company

logger = get_logger(__name__)


async def backfill_company_members(*, limit: int | None = None) -> int:
    """Пишет tuples для всех company.members. Возвращает число sync-вызовов."""
    settings = get_settings()
    if not settings.openfga.enabled:
        raise RuntimeError("openfga.enabled must be true for company backfill")
    authz = build_authz_service()
    if not authz.enabled:
        raise RuntimeError("openfga.enabled must be true for company backfill")
    written = 0
    companies = await Company.list(limit=10_000)
    try:
        for company in companies:
            if limit is not None and written >= limit:
                break
            for user_id, roles in company.members.items():
                if limit is not None and written >= limit:
                    break
                await sync_company_member_roles(
                    authz,
                    company_id=company.company_id,
                    user_id=user_id,
                    roles=roles,
                )
                written += 1
    finally:
        await authz.close()
    logger.info("authz.company.backfill.complete.tuples_synced", tuples_synced=written)
    return written


async def reconcile_after_drain(
    authz: AuthzService,
    *,
    company_id: str,
    user_id: str,
    revision: int,
) -> None:
    """Offline only. Never write OpenFGA or infer a permission from the roster."""
    obj, subject = AuthzObject.company(company_id), AuthzSubject.user(user_id)
    scope = company_grant_scope(obj, subject)
    epoch = await CompanyGrantEpoch.objects.filter(scope=scope).get_or_none()
    if epoch is None or epoch.revision != revision or revision <= 0:
        raise ValueError("Unknown or stale company grant revision")
    company = await Company.get(company_id)
    if company is None:
        raise ValueError("Missing company")
    roles = company.members.get(user_id, [])
    actual = await authz.list_tuples(
        obj,
        subject=subject,
        consistency=AuthzConsistency.HIGHER_CONSISTENCY,
    )
    if set(actual) != set(company_role_tuples(company_id, user_id, roles)):
        raise ValueError("OpenFGA differs from company roster")
    await epoch.confirm_after_drain(company_id, user_id, set(roles))
    logger.info(
        "authz.company.reconciled",
        company_id=company_id,
        user_id=user_id,
        previous_revision=revision,
        pending=epoch.pending,
        uncertain=epoch.uncertain,
    )


class _Repair(argparse.Namespace):
    company: str = ""
    user: str = ""
    drained_revision: int = 0


def _repair_args(args: list[str]) -> _Repair:
    parser = argparse.ArgumentParser(
        description="Reconcile one stopped writer after all role writers have drained"
    )
    _ = parser.add_argument("--company", required=True)
    _ = parser.add_argument("--user", required=True)
    _ = parser.add_argument("--drained-revision", type=int, required=True)
    result = _Repair()
    _ = parser.parse_args(args, namespace=result)
    return result


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    repair = _repair_args(args[1:]) if args[:1] == ["reconcile"] else None
    limit = (
        None if repair else parse_backfill_limit("Backfill company membership into OpenFGA", args)
    )

    async def _run() -> int:
        settings = get_settings()
        shared_url = settings.database.shared_url
        if shared_url is None or shared_url == "":
            raise RuntimeError("database.shared_url is required for company authz backfill")
        await init_oxyde_databases(default_url=shared_url, shared_url=shared_url)
        try:
            if repair is None:
                return await backfill_company_members(limit=limit)
            authz = build_authz_service()
            try:
                await reconcile_after_drain(
                    authz,
                    company_id=repair.company,
                    user_id=repair.user,
                    revision=repair.drained_revision,
                )
                return 1
            finally:
                await authz.close()
        finally:
            await close_oxyde_databases()

    written = asyncio.run(_run())
    verb = "reconciled" if repair else "synced"
    _ = sys.stdout.write(f"{verb}={written}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
