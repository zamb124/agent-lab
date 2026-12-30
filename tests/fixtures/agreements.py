"""Exercise the real presentation and acceptance endpoints with test identities."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from http.cookies import SimpleCookie
from typing import Literal

import pytest
from httpx2 import AsyncClient

from core.config.models import LegalRelease
from core.context import reset_context, set_context
from core.identity.authority import set_workspace_hold
from core.identity.legal_access import edition
from core.models.context_models import Context
from core.models.identity_models import Company, LegalRecord, User
from core.models.payment_models import PaymentQuote, ReceiptTerms
from core.platform_brand.resolver import require_brand_resolver, resolve_brand
from core.types import JsonObject, parse_json_object
from core.utils.time import utcnow


async def acceptance(
    client: AsyncClient, headers: dict[str, str], path: str, payload: JsonObject,
) -> JsonObject:
    response = await client.post(f"/frontend/api/{path}/offer", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    offer = parse_json_object(response.text)
    return {
        "offer_id": offer["offer_id"], "digest": offer["digest"], "adult": True,
        "accepted": True, "authorized": False,
    }


async def workspace_request(
    client: AsyncClient, headers: dict[str, str], name: str, slug: str,
) -> JsonObject:
    draft: JsonObject = {"name": name, "slug": slug}
    request: JsonObject = {"draft": draft, "party": {"kind": "personal", "authority": "self", "inn": ""}}
    return {"draft": draft, "confirmation": await acceptance(client, headers, "companies", request)}


async def join_request(client: AsyncClient, headers: dict[str, str], code: str) -> JsonObject:
    request: JsonObject = {"short_code": code}
    return {**request, "confirmation": await acceptance(client, headers, "invites", request)}


class BusinessWorkspace:
    """An accepted company on the isolated stack."""

    def __init__(self, company: Company, token: str) -> None:
        self.company = company
        self.token = token

    @contextmanager
    def as_owner(self) -> Iterator[None]:
        assert self.company.owner_user_id
        owner = User(user_id=self.company.owner_user_id, name="Тест")
        token = set_context(Context(active_company=self.company, user=owner, auth_token=self.token))
        try:
            yield
        finally:
            reset_context(token)

    async def hold(self, held: bool, *, actor_id: str = "test-incident") -> None:
        receipt = await LegalRecord.get(str(self.company.metadata["agreement_id"]))
        assert receipt is not None
        await set_workspace_hold(receipt, actor_id=actor_id, held=held)


async def business_workspace(
    client: AsyncClient, applicant: dict[str, str], unique_id: str, *, domain: str = "linnex.io",
) -> BusinessWorkspace:
    applicant = {**applicant, "Host": domain}
    slug = f"firm-{unique_id}"[:46]
    draft = {"name": "Маяк", "slug": slug}
    path = "/frontend/api/companies"
    request: JsonObject = {"draft": draft, "party": {
        "kind": "company", "authority": "director", "inn": "1234567890", "registered_name": "ООО «Маяк»",
    }}
    confirmation = await acceptance(client, applicant, "companies", request)
    accepted = await client.post(path, headers=applicant, json={
        "draft": draft, "confirmation": {**confirmation, "authorized": True},
    })
    assert accepted.status_code == 200, accepted.text
    company = await Company.by_subdomain(slug)
    assert company is not None and company.owner_user_id
    # The HTTP transport connects to a loopback IP and cannot store cookies for the requested host.
    cookies = SimpleCookie()
    for header in accepted.headers.get_list("set-cookie"):
        cookies.load(header)
    return BusinessWorkspace(company, cookies["auth_token"].value)


def allow_test_checkout(
    monkeypatch: pytest.MonkeyPatch, domain: str, *, personal_card: ReceiptTerms | None = None,
) -> LegalRelease:
    server = require_brand_resolver().server
    assert server.env == "test"
    release = LegalRelease(
        parties=frozenset({"company"}) if personal_card is None else frozenset({"personal"}),
        terms_sha256=edition(domain, resolve_brand(domain)),
        approved_at=utcnow() - timedelta(minutes=5), expires_at=utcnow() + timedelta(minutes=10),
        contracts="2" * 64, security="3" * 64, data_map="4" * 64,
        payments="5" * 64, invoice_vat="exempt" if personal_card is None else None, card_receipt=personal_card,
    )
    monkeypatch.setitem(server.legal_releases, domain, release)
    return release


async def checkout_request(
    client: AsyncClient, headers: dict[str, str], amount: float, method: Literal["invoice", "card"],
) -> JsonObject:
    order: JsonObject = {"amount": amount, "method": method}
    response = await client.post("/frontend/api/billing/topup/quote", headers=headers, json=order)
    assert response.status_code == 200, response.text
    quote = PaymentQuote.model_validate_json(response.text)
    return {**order, "quote_id": quote.quote_id, "digest": quote.digest, "confirmed": True}
