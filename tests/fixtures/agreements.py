"""Exercise the real presentation and acceptance endpoints with test identities."""

from collections.abc import Iterator
from contextlib import contextmanager
from http.cookies import SimpleCookie
from typing import Literal

from httpx2 import AsyncClient

from core.context import reset_context, set_context
from core.identity.authority import set_workspace_hold
from core.models.context_models import Context
from core.models.identity_models import Company, LegalRecord, User
from core.models.payment_models import PaymentQuote
from core.types import JsonObject, parse_json_object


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
    client: AsyncClient, applicant: dict[str, str], unique_id: str, *, domain: str = "linnex.io", personal: bool = False,
) -> BusinessWorkspace:
    applicant = {**applicant, "Host": domain}
    slug = f"firm-{unique_id}"[:46]
    draft = {"name": "Маяк", "slug": slug}
    path = "/frontend/api/companies"
    request: JsonObject = {"draft": draft, "party": {
        "kind": "company", "authority": "director", "inn": "1234567890", "registered_name": "ООО «Маяк»",
    }}
    if personal:
        body = await workspace_request(client, applicant, "Маяк", slug)
    else:
        confirmation = await acceptance(client, applicant, "companies", request)
        body = {"draft": draft, "confirmation": {**confirmation, "authorized": True}}
    accepted = await client.post(path, headers=applicant, json=body)
    assert accepted.status_code == 200, accepted.text
    company = await Company.by_subdomain(slug)
    assert company is not None and company.owner_user_id
    # The HTTP transport connects to a loopback IP and cannot store cookies for the requested host.
    cookies = SimpleCookie()
    for header in accepted.headers.get_list("set-cookie"):
        cookies.load(header)
    return BusinessWorkspace(company, cookies["auth_token"].value)


async def checkout_request(
    client: AsyncClient, headers: dict[str, str], amount: float, method: Literal["invoice", "card"],
) -> JsonObject:
    order: JsonObject = {"amount": amount, "method": method}
    response = await client.post("/frontend/api/billing/topup/quote", headers=headers, json=order)
    assert response.status_code == 200, response.text
    quote = PaymentQuote.model_validate_json(response.text)
    return {**order, "quote_id": quote.quote_id, "digest": quote.digest, "confirmed": True}
