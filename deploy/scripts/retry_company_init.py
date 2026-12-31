"""Check onboarding eligibility or retry one failed company via the normal Idle queue.

Run in the deployed Frontend environment. Inspect existing Flows, skills and demo
variables before applying, since the registry can republish installed templates.
"""

import argparse
import asyncio

from oxyde import atomic

from apps.idle.tasks.task_names import TASK_INIT_NEW_COMPANY
from core.config import get_settings
from core.db.oxyde_runtime import oxyde_databases
from core.di.platform_brand import brand_context
from core.errors.boundary import PlatformAccessDeniedError
from core.identity.legal_access import check_workspace
from core.models.i18n_models import Language
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, User
from core.tasks import enqueue


class _Args(argparse.Namespace):
    subdomains: list[str] | None = None
    apply: bool = False


async def retry_company_init(subdomain: str, *, apply: bool) -> str:
    company = await Company.by_subdomain(subdomain)
    if company is None:
        raise ValueError("Unknown company")
    if company.company_id in {SYSTEM_COMPANY_ID, "demo"}:
        return "dedicated bootstrap"

    # Serialize retries with activation and the worker's first status update.
    async with atomic(using="shared"):
        if apply:
            company = await Company.lock_by_id(company.company_id)
        owner_id = company.owner_user_id
        if company.subdomain != subdomain or company.status != "active" or not owner_id:
            raise ValueError("Expected an active company with an owner")
        try:
            _ = await check_workspace(company, owner_id)
        except PlatformAccessDeniedError as exc:
            if apply:
                raise
            return f"blocked ({exc.error_code})"
        if company.metadata.get("initialization_status") != "failed":
            return "skip (initialization has not failed)"
        owner = await User.get(owner_id)
        if not owner or not company.members.get(owner_id) or company.company_id not in owner.companies:
            raise ValueError("Invalid owner membership")
        language = Language(owner.ui_preferences.get("language", Language.RU.value))
        if not apply:
            return f"eligible ({language.value})"
        _ = await Company.record_initialization(company.company_id, "pending")
        task = await enqueue(
            TASK_INIT_NEW_COMPANY,
            company_id=company.company_id,
            company_name=company.name,
            subdomain=subdomain,
            owner_user_id=owner_id,
            language=language.value,
            service_name="frontend",
            background_kind="company_init_retry",
        )
        return f"queued {task.task_id}"


async def main(subdomains: list[str], *, apply: bool) -> None:
    settings = get_settings()
    shared = settings.database.shared_url
    with brand_context(settings):
        async with oxyde_databases(default_url=shared, shared_url=shared):
            for subdomain in subdomains:
                result = await retry_company_init(subdomain, apply=apply)
                print(f"company-init {subdomain} {result}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("subdomains", nargs="+")
    _ = parser.add_argument("--apply", action="store_true", help="Enqueue one verified failed workspace")
    args = parser.parse_args(namespace=_Args())
    if not args.subdomains or (args.apply and len(args.subdomains) != 1):
        parser.error("--apply requires exactly one subdomain")
    asyncio.run(main(args.subdomains, apply=args.apply))
