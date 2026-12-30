"""One seller check for publication, cached storefronts and checkout."""

from __future__ import annotations

import json

from apps.shop.models import Shop
from core.config.models import SellerTerms
from core.errors.boundary import PlatformConflictError
from core.identity.legal_access import agreement_for, require_release
from core.models.identity_models import Company
from core.models.identity_models.legal_record import document_digest
from core.platform_brand.resolver import require_brand_resolver
from core.types import JsonObject


def seller_copy(shop_id: str, seller: SellerTerms) -> JsonObject:
    data: JsonObject = seller.model_dump(mode="json", exclude={"agreement_sha256", "evidence_sha256"})
    data["digest"] = document_digest(json.dumps([shop_id, seller.agreement_sha256, data], sort_keys=True))
    return data


async def require_seller(shop: Shop) -> JsonObject:
    if require_brand_resolver().server.env in ("test", "development"):
        return {}
    company = await Company.get(shop.company_id)
    if company and company.status == "active":
        verified = await agreement_for(company)
        contract = verified.receipt
        release = await require_release(contract.host)
        seller = release.shops.get(shop.shop_id) if release else None
        if seller and seller.agreement_sha256 == contract.digest:
            original = verified.original
            party = original.verified_data().get("party")
            if isinstance(party, dict) and party.get("inn") == seller.inn:
                return seller_copy(shop.shop_id, seller)
    raise PlatformConflictError("Verified seller details required", error_code="seller_required")
