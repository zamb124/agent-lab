"""Resume Shop seeding after a verified failure at the final loyalty step.

Run in the Shop pod. Pass the original draft's exact creation time from the
failed job. The normal worker owns all new templates and skips existing ones.
"""

import argparse
import asyncio
from datetime import datetime

from apps.shop.config import ShopSettings
from apps.shop.di import ShopDi
from apps.shop.models.enums import ShopStatus
from apps.shop.models.loyalty_program import ShopLoyaltyProgram
from apps.shop.models.order import ShopOrder
from apps.shop.models.product import ShopProduct
from apps.shop.models.shop import Shop
from apps.shop.seed import DEMO_TEMPLATES
from apps.shop.services.seed_service import _sha
from apps.shop.tasks.task_names import SHOP_SEED_DEMO_COMPANY
from core.app.factory import prepare_service_settings
from core.di.kit import ProcessIdentity
from core.di.platform_brand import brand_context
from core.di.process import open_di
from core.identity.legal_access import check_workspace
from core.models.identity_models import Company
from core.tasks import enqueue


async def resume(di: ShopDi, subdomain: str, template: str, created: datetime, *, apply: bool) -> None:
    company = await Company.by_subdomain(subdomain)
    if not company or not company.owner_user_id or not di.settings.demo_seed_enabled:
        raise ValueError("Expected a company with an owner and demo seeding enabled")
    owner = company.owner_user_id
    _ = await check_workspace(company, owner)
    cid = company.company_id
    spec = next(t for t in DEMO_TEMPLATES if t.key == template)
    shop_id = f"demo:{template}:{cid}"
    shop = await Shop.get_by_id(shop_id)
    if (
        not shop or shop.company_id != cid or shop.demo_template != template
        or shop.created_by_user_id != owner or shop.status != ShopStatus.DRAFT
        or shop.created_at != created or shop.updated_at != created or shop.published_at
        or not spec.loyalty
    ):
        raise ValueError("Expected the original, untouched draft")
    if (
        await ShopProduct.count_by_shop(shop_id) != len(spec.products)
        or await ShopOrder.count_by_shop(shop_id) != len(spec.orders)
    ):
        raise ValueError("The draft has missing or additional products or orders")
    missing: list[str] = []
    for tpl in DEMO_TEMPLATES:
        if await Shop.get_by_id_with_deleted(f"demo:{tpl.key}:{cid}") is None:
            missing.append(tpl.key)
    needs_loyalty = await ShopLoyaltyProgram.get_by_shop(shop_id) is None
    print(f"shop-recovery {subdomain} {template} needs_loyalty={needs_loyalty} missing={missing}")
    if not apply:
        return
    if needs_loyalty:
        await di.seed_service._seed_loyalty(template, _sha(cid, 16), shop_id, spec)
        if await ShopLoyaltyProgram.get_by_shop(shop_id) is None:
            raise RuntimeError("Missing loyalty program after seed")
        print("shop-recovery loyalty restored")
    if missing:
        task = await enqueue(
            SHOP_SEED_DEMO_COMPANY, company_id=cid, owner_user_id=owner,
            service_name="shop", background_kind="shop_demo_resume",
        )
        print(f"shop-recovery queued {task.task_id}")


class _Args(argparse.Namespace):
    subdomain: str = ""
    template: str = ""
    created: datetime | None = None
    apply: bool = False


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("subdomain")
    _ = parser.add_argument("template", choices=[t.key for t in DEMO_TEMPLATES])
    _ = parser.add_argument("created", type=datetime.fromisoformat)
    _ = parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(namespace=_Args())
    if args.created is None or args.created.tzinfo is None:
        parser.error("Pass the original creation timestamp with a UTC offset")
    settings, _, segment = prepare_service_settings("shop", ShopSettings, documentation_gateway_prefix=None)
    with brand_context(settings):
        async with open_di(
            ShopDi, settings=settings, identity=ProcessIdentity(service_name="shop", files_route_segment=segment),
            database="shop_url",
        ) as di:
            await resume(di, args.subdomain, args.template, args.created, apply=args.apply)


if __name__ == "__main__":
    asyncio.run(main())
