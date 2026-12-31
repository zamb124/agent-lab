"""Access and exact-text evidence at the workspace HTTP boundary."""

import asyncio
import hashlib
import json
import sys
from base64 import b64decode
from datetime import timedelta
from decimal import Decimal
from http.cookies import SimpleCookie
from pathlib import Path
from uuid import uuid4

import pymupdf
import pytest
from httpx2 import AsyncClient
from oxyde import atomic

from apps.frontend.di import FrontendDi
from apps.idle.tasks.company_init_tasks import file_contract
from core.billing.router import RouterAdmission, RouterReceipt, RouterUsage
from core.clients.payment.tinkoff_provider import TinkoffProvider
from core.clients.payment.tinkoff_token import compute_tinkoff_token
from core.config import get_settings
from core.config.models import LegalRelease
from core.errors.boundary import PlatformAccessDeniedError, PlatformUnavailableError
from core.identity.agreements import Offer
from core.identity.legal_access import agreement_for, check_workspace, edition
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, LegalRecord, PendingProposal
from core.models.payment_models import (
    PaymentProviderType,
    PaymentQuote,
    PaymentStatus,
    PaymentSyncOperation,
    ReceiptTerms,
)
from core.models.payment_transaction import PaymentTransaction
from core.models.router_operation import RouterOperation
from core.payments.invoices import StatementTransfer, check_transfers
from core.payments.reimbursement import RegisterControl, reconcile_registers
from core.platform_brand.resolver import require_brand_resolver, resolve_brand
from core.types import JsonObject, parse_json_array, parse_json_object, require_json_object
from core.utils.time import format_instant, utcnow
from core.worktracker.models import UserActor, WorkQueue
from scripts.tools.legal_evidence import main as verify_command
from scripts.tools.legal_evidence import verify_export
from tests.fixtures.agreements import (
    acceptance,
    business_workspace,
    checkout_request,
    workspace_request,
)
from tests.fixtures.payments import require_configured_provider
from tests.fixtures.router_billing import AGE, admit, service

API = "/frontend/api/companies"
pytestmark = pytest.mark.asyncio


def _copy_for(text: str, digest: str) -> JsonObject:
    records = [require_json_object(row) for row in parse_json_array(text)]
    copies = [item for item in records if item["original_sha256"] == digest]
    assert len(copies) == 1
    return copies[0]


async def test_unaccepted_or_altered_offer_never_creates_workspace(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str,
) -> None:
    slug = f"binding-{unique_id}"[:48]
    request = await workspace_request(frontend_client, auth_headers, "Test", slug)
    draft, confirmation = request["draft"], request["confirmation"]
    assert isinstance(confirmation, dict) and isinstance(draft, dict)
    for payload in [
        draft,
        {**request, "draft": {**draft, "name": "Changed"}},
        *[{**request, "confirmation": {**confirmation, **change}} for change in [
            {"adult": False}, {"adult": "true"}, {"authorized": True},
            {"digest": "0" * 64}, {"accepted": False}, {"offer_id": "f" * 32},
        ]],
    ]:
        result = await frontend_client.post(API, headers=auth_headers, json=payload)
        assert result.status_code in {400, 403, 422}, result.text
    assert await Company.by_subdomain(slug) is None


@pytest.mark.parametrize("role", ("director", "proxy", "self"))
async def test_immediate_business_activation_requires_explicit_declaration(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str, role: str,
) -> None:
    company = role != "self"
    draft = {"name": "Business", "slug": f"biz-{unique_id}"[:46]}
    party = {"kind": "company" if company else "entrepreneur", "authority": role,
             "registered_name": "ООО Пример" if company else "ИП Пример",
             "inn": "1234567890" if company else "123456789012"}
    confirmation = await acceptance(frontend_client, auth_headers, "companies", {"draft": draft, "party": party})
    body = {"draft": draft, "confirmation": {**confirmation, "authorized": company}}
    wrong = {**body, "confirmation": {**confirmation, "authorized": not company}}
    assert (await frontend_client.post(API, headers=auth_headers, json=wrong)).status_code == 403
    assert await Company.by_subdomain(draft["slug"]) is None
    response = await frontend_client.post(API, headers=auth_headers, json=body)
    assert response.status_code == 200, response.text
    workspace = await Company.by_subdomain(draft["slug"])
    assert workspace and workspace.status == "active"
    data = (await agreement_for(workspace)).original.verified_data()
    assert data["party"] == party and "review_id" not in data
    assert (await frontend_client.post(f"{API}/review", headers=auth_headers, json={})).status_code in (404, 405)


async def test_archive_has_one_exact_copy_on_replay(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str,
) -> None:
    draft = {"name": "Test", "slug": f"archive-{unique_id}"[:48]}
    party = {"kind": "personal", "authority": "self", "inn": ""}
    response = await frontend_client.post(f"{API}/offer", headers=auth_headers, json={"draft": draft, "party": party})
    assert response.status_code == 200, response.text
    offer = Offer.model_validate_json(response.text)
    confirmation = {
        "offer_id": offer.offer_id, "digest": offer.digest,
        "adult": True, "accepted": True, "authorized": False,
    }
    request = {"draft": draft, "confirmation": confirmation}
    preview = await PendingProposal.get(offer.offer_id)
    assert preview and preview.digest == offer.digest and preview.expires_at == offer.expires_at
    assert await LegalRecord.get(offer.offer_id) is None
    first, second = await asyncio.gather(
        frontend_client.post(API, headers=auth_headers, json=request),
        frontend_client.post(API, headers=auth_headers, json=request),
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert await PendingProposal.get(offer.offer_id) is None
    assert first.json() == second.json()
    replay = await frontend_client.post(API, headers=auth_headers, json=request)
    assert replay.status_code == 200 and replay.json() == first.json(), replay.text
    company = await Company.by_subdomain(draft["slug"])
    assert company and company.status == "active"
    original = (await agreement_for(company)).original
    assert original.digest == offer.digest and original.body == preview.body
    result = await frontend_client.get(f"{API}/documents", headers=auth_headers)
    assert result.status_code == 200, result.text
    assert "no-store" in result.headers["cache-control"]
    entry = _copy_for(result.text, offer.digest)
    assert isinstance(entry["original"], str) and isinstance(entry["record"], str) and isinstance(entry["sha256"], str)
    assert hashlib.sha256(entry["record"].encode()).hexdigest() == entry["sha256"]
    assert hashlib.sha256(entry["original"].encode()).hexdigest() == offer.digest
    assert json.loads(entry["original"])["data"]["presentation"]["text"] == offer.text
    record = parse_json_object(entry["record"])
    details = require_json_object(record["data"])
    assert details["confirmation"] == confirmation
    assert details["received_at"] and record["recorded_at"]
    assert record["subject"] == first.json()["company_id"]
    assert verify_export(entry, entry["sha256"]) == (entry["sha256"],)
    assert verify_export([entry], entry["sha256"]) == (entry["sha256"],)
    for invalid in ([], [entry, entry], [entry, {**entry, "original": entry["original"] + " "}]):
        with pytest.raises(ValueError):
            _ = verify_export(invalid)
    with pytest.raises(ValueError):
        _ = verify_export(entry, "0" * 64)
    with pytest.raises(ValueError):
        _ = verify_export({**entry, "original": entry["original"] + " "})
    # A receipt cannot have been recorded before the confirmation reached the server.
    changed = json.dumps({**record, "recorded_at": format_instant(utcnow() - timedelta(days=1))},
                         sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    with pytest.raises(ValueError):
        _ = verify_export({**entry, "record": changed, "sha256": hashlib.sha256(changed.encode()).hexdigest()})
    # Two individually valid checksums cannot join the wrong actor to an offer.
    record["actor"] = "somebody-else"
    changed = json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    with pytest.raises(ValueError):
        _ = verify_export({**entry, "record": changed, "sha256": hashlib.sha256(changed.encode()).hexdigest()})


async def test_export_checks_all_workspaces_even_when_one_receipt_has_a_reference(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str,
) -> None:
    receipts: list[str] = []
    for prefix in ("north", "south"):
        slug = f"{prefix}-{unique_id}"[:46]
        request = await workspace_request(frontend_client, auth_headers, "Test", slug)
        created = await frontend_client.post(API, headers=auth_headers, json=request)
        assert created.status_code == 200, created.text
        company = await Company.by_subdomain(slug)
        assert company is not None
        receipts.append((await agreement_for(company)).receipt.digest)
    result = await frontend_client.get(f"{API}/documents?limit=2", headers=auth_headers)
    assert result.status_code == 200, result.text
    archive = parse_json_array(result.text)
    assert verify_export(archive, receipts[0]) == tuple(reversed(receipts))
    damaged = {**require_json_object(archive[0]), "original_sha256": "0" * 64}
    with pytest.raises(ValueError):
        _ = verify_export([archive[1], damaged], receipts[0])


@pytest.mark.parametrize("dependency", ["set_company_member_roles", "ensure_personal_namespace_for_user", "enqueue"])
async def test_activation_retry_never_accepts_twice(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str,
    monkeypatch: pytest.MonkeyPatch, dependency: str,
) -> None:
    slug = f"recover-{unique_id}"[:46]
    request = await workspace_request(frontend_client, auth_headers, "Recovery", slug)

    async def unavailable(*_args: object, **_kwargs: object) -> None:
        raise PlatformUnavailableError("Test failure during activation")

    with monkeypatch.context() as patch:
        patch.setattr(f"apps.frontend.realtime.companies_operations.{dependency}", unavailable)
        failed = await frontend_client.post(API, headers=auth_headers, json=request)
        assert failed.status_code == 503, failed.text
    company = await Company.by_subdomain(slug)
    assert company and company.status == "provisioning"
    with pytest.raises(PlatformAccessDeniedError):
        _ = await check_workspace(company, company.owner_user_id)
    assert await LegalRecord.get(f"activated:{company.company_id}") is None
    receipt = await LegalRecord.get(str(company.metadata["agreement_id"]))
    assert receipt is not None
    recovered = await frontend_client.post(API, headers=auth_headers, json=request)
    assert recovered.status_code == 200, recovered.text
    resumed = await Company.by_subdomain(slug)
    assert resumed and resumed.status == "active" and resumed.company_id == company.company_id
    verified = await agreement_for(resumed)
    assert verified.receipt.digest == receipt.digest


@pytest.mark.parametrize(("kind", "role", "inn", "name"), [
    ("personal", "self", "", ""),
    ("self_employed", "self", "", ""),
    ("entrepreneur", "self", "123456789012", "ИП Маяк М. М."),
    ("company", "director", "1234567890", "ООО Маяк"),
    ("company", "proxy", "1234567890", "ООО Маяк"),
])
async def test_production_self_service_without_operator_approval(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str, monkeypatch: pytest.MonkeyPatch,
    kind: str, role: str, inn: str, name: str,
) -> None:
    """Run the real admission branch against isolated test services. Never call the bank."""
    domain = "linnex.io"
    resolver = require_brand_resolver()
    assert resolver.server.env == "test"
    monkeypatch.setattr(resolver, "server", resolver.server.model_copy(update={"env": "production", "legal_releases": {}}))
    _ = require_configured_provider()
    headers = {**auth_headers, "Host": domain}
    slug = f"self-{unique_id}"[:46]
    draft: JsonObject = {"name": "Маяк", "slug": slug}
    party: JsonObject = {"kind": kind, "authority": role, "inn": inn, "registered_name": name}
    confirmation = await acceptance(frontend_client, headers, "companies", {"draft": draft, "party": party})
    confirmation["authorized"] = kind == "company"
    request = {"draft": draft, "confirmation": confirmation}
    response = await frontend_client.post(API, headers=headers, json=request)
    assert response.status_code == 200, response.text
    company = await Company.by_subdomain(slug)
    assert company and company.status == "active"
    assert await check_workspace(company, company.owner_user_id, domain=domain) == domain
    agreement = await agreement_for(company)
    original = agreement.original.verified_data()
    assert original["environment"] == "production" and original["contracts"] is None
    assert original["edition"] == edition(domain, resolve_brand(domain)) and original["party"] == party
    assert agreement.original.digest == confirmation["digest"] and agreement.receipt.verified_data()["received_at"]
    repeated = await frontend_client.post(API, headers=headers, json=request)
    assert repeated.status_code == 200 and repeated.json()["company_id"] == company.company_id
    cookies = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookies.load(header)
    owner = {"Authorization": f"Bearer {cookies['auth_token'].value}", "Host": f"{slug}.{domain}"}
    options = await frontend_client.get("/frontend/api/billing/subscription", headers=owner)
    assert options.status_code == 200, options.text
    assert options.json()["can_topup"] is True and options.json()["can_invoice"] is bool(inn)
    _ = await checkout_request(frontend_client, owner, 250, "card")
    invoice = await frontend_client.post(
        "/frontend/api/billing/topup/quote", headers=owner, json={"amount": 250, "method": "invoice"},
    )
    assert invoice.status_code == (200 if inn else 403), invoice.text
    assert not resolver.server.legal_releases


@pytest.mark.parametrize("endpoint", ["embeddings", "rerank", "chat/completions"])
async def test_production_router_without_archive_respects_workspace_hold(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str, monkeypatch: pytest.MonkeyPatch,
    system_user_id: str, endpoint: str,
) -> None:
    resolver = require_brand_resolver()
    monkeypatch.setattr(resolver, "server", resolver.server.model_copy(update={"env": "production", "legal_releases": {}}))
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    owner = workspace.company.owner_user_id
    assert owner
    billing = service()
    chat = endpoint == "chat/completions"
    for company_id, user_id in ((SYSTEM_COMPANY_ID, system_user_id), (workspace.company.company_id, owner)):
        request = RouterAdmission(
            operation_id=uuid4(), request_digest="e" * 64, company_id=company_id, user_id=user_id,
            project_id="inference", principal_id=f"inference:{user_id}", connection_revision="v1",
            endpoint=endpoint, model_id="local", cost_origin="platform",
            free_provider="inference" if chat else None, inference_units=None if chat else 4,
        )
        operation = await admit(billing, request, max_age=AGE)
        assert operation.state == "admitted" and operation.held_rub == 0
        receipt = RouterReceipt(
            operation_id=request.operation_id, outcome="completed", inference_units=request.inference_units,
            usage=RouterUsage(prompt_tokens=5, completion_tokens=2, total_tokens=7) if chat else None,
        )
        settled, fresh = await billing.settle_router_operation(company_id, receipt)
        assert fresh and settled.state == "settled" and settled.charged_rub == 0

        if company_id == workspace.company.company_id:
            await workspace.hold(True)
            blocked = request.model_copy(update={"operation_id": uuid4()})
            with pytest.raises(PlatformAccessDeniedError) as denied:
                _ = await admit(billing, blocked, max_age=AGE)
            assert denied.value.error_code == "workspace_suspended"
            assert await RouterOperation.get(str(blocked.operation_id)) is None


async def test_public_offer_without_archive_cannot_silently_change_edition(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    slug = f"stale-{unique_id}"[:46]
    request = await workspace_request(frontend_client, auth_headers, "Маяк", slug)
    monkeypatch.setattr("core.identity.legal_access.edition", lambda *_args: "f" * 64)
    changed = await frontend_client.post(API, headers=auth_headers, json=request)
    assert changed.status_code == 409 and changed.json()["error_code"] == "offer_changed"
    assert await Company.by_subdomain(slug) is None


async def test_rollover_preserves_only_explicitly_approved_unexpired_offers(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    domain = "linnex.io"
    server = require_brand_resolver().server
    assert server.env == "test"
    first = LegalRelease(
        parties=frozenset({"personal"}), terms_sha256=edition(domain, resolve_brand(domain)),
        approved_at=utcnow() - timedelta(minutes=5), expires_at=utcnow() + timedelta(minutes=10),
        contracts="2" * 64, security="3" * 64, data_map="4" * 64,
    )
    monkeypatch.setitem(server.legal_releases, domain, first)
    slug = f"edition-{unique_id}"[:46]
    request = await workspace_request(frontend_client, auth_headers, "Edition", slug)
    confirmation = require_json_object(request["confirmation"])

    def updated_edition(*_args: object) -> str:
        return "a" * 64

    monkeypatch.setattr("core.identity.legal_access.edition", updated_edition)
    current = first.model_copy(update={"terms_sha256": updated_edition(), "contracts": "b" * 64})
    for previous in [{}, {first.terms_sha256: current.contracts}]:
        monkeypatch.setitem(server.legal_releases, domain, current.model_copy(update={"outstanding_offers": previous}))
        expired = await frontend_client.post(API, headers=auth_headers, json=request)
        assert expired.status_code == 409, expired.text
        assert await Company.by_subdomain(slug) is None
    prior = {first.terms_sha256: first.contracts}
    monkeypatch.setitem(server.legal_releases, domain, current.model_copy(update={"outstanding_offers": prior}))
    created = await frontend_client.post(API, headers=auth_headers, json=request)
    assert created.status_code == 200, created.text
    company = await Company.by_subdomain(slug)
    assert company is not None
    agreement = await agreement_for(company)
    assert agreement.original.digest == confirmation["digest"]
    assert agreement.original.verified_data()["edition"] == first.terms_sha256
    monkeypatch.setitem(server.legal_releases, domain, current)
    replayed = await frontend_client.post(API, headers=auth_headers, json=request)
    assert replayed.status_code == 200 and replayed.json()["company_id"] == company.company_id
    assert (await agreement_for(company)).receipt.digest == agreement.receipt.digest


async def test_contract_ticket_and_invoice_reconciliation(
    frontend_client: AsyncClient, auth_headers: dict[str, str], auth_headers_system: dict[str, str],
    frontend_di: FrontendDi, system_user_id: str, unique_id: str, monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    domain = "linnex.io"
    server = require_brand_resolver().server
    assert domain not in server.legal_releases
    bank = require_configured_provider()
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    company = workspace.company
    admin = auth_headers_system
    owner = {"Authorization": f"Bearer {workspace.token}", "Host": f"{company.subdomain}.{domain}"}
    agreement = await agreement_for(company)
    pending = LegalRecord.unfiled_by_recorded_at_and_record_id_asc
    reference = agreement.receipt.record_id
    pdf_path = f"{API}/documents/pdf?receipt={reference}"
    printable = await frontend_client.get(pdf_path, headers=owner)
    assert printable.status_code == 200 and printable.content.startswith(b"%PDF")
    assert printable.headers["content-type"] == "application/pdf"
    assert printable.headers["cache-control"] == "private, no-store"
    assert printable.headers["x-content-type-options"] == "nosniff"
    assert printable.headers["content-disposition"].startswith("attachment;")
    assert printable.content == (await frontend_client.get(pdf_path, headers=owner)).content
    assert (await frontend_client.get(pdf_path, headers=admin)).status_code == 404
    other_domain = {**owner, "Host": "agents-lab.ru"}
    assert (await frontend_client.get(pdf_path, headers=other_domain)).status_code in (403, 404)
    assert (await frontend_client.get(f"{API}/documents/pdf?receipt=activated:123", headers=owner)).status_code in (400, 422)
    assert reference in await pending(10000)
    # A worker can stop after creating the ticket but before acknowledging it.
    ticket = await frontend_di.work_items.archive_contract(agreement.original.record_id)
    assert await file_contract(reference, frontend_di.work_items)
    assert not await file_contract(reference, frontend_di.work_items)
    assert reference not in await pending(10000)
    filed = await LegalRecord.get("filed:" + reference)
    assert filed and filed.verified_data()["ticket"] == ticket.work_item_id
    assert ticket.queue_only and ticket.state.value == "done"
    assert (await frontend_di.work_items.archive_contract(agreement.original.record_id)).work_item_id == ticket.work_item_id
    url = f"{API}/contracts/{ticket.work_item_id}"
    assert (await frontend_client.get(url, headers=owner)).status_code in (403, 404)
    if WorkQueue.CONTRACTS_ID not in await frontend_di.work_items.operator_queue_ids(system_user_id):
        assert (await frontend_client.get(url, headers=admin)).status_code in (403, 404)
        _ = await frontend_di.work_items.add_queue_member(
            company_id="system", work_queue_id=WorkQueue.CONTRACTS_ID, member=UserActor(user_id=system_user_id),
        )
    copy = await frontend_client.get(url, headers=admin)
    assert copy.status_code == 200, copy.text
    assert verify_export(parse_json_object(copy.text)) == (agreement.receipt.digest,)
    path = "/frontend/api/billing/topup"
    options = await frontend_client.get("/frontend/api/billing/subscription", headers=owner)
    assert options.status_code == 200, options.text
    assert options.json()["can_invoice"] and options.json()["can_topup"]

    async def create() -> tuple[str, JsonObject]:
        body = await checkout_request(frontend_client, owner, 527.14, "invoice")
        result, second = await asyncio.gather(
            frontend_client.post(path, headers=owner, json=body),
            frontend_client.post(path, headers=owner, json=body),
        )
        assert result.status_code == second.status_code == 200, (result.text, second.text)
        replay = await frontend_client.post(path, headers=owner, json=body)
        assert replay.json() == second.json() == result.json()
        number = result.json()["transaction_id"]
        assert number == "LX-" + str(body["quote_id"]).upper()
        purpose = result.json()["payment_purpose"]
        assert number in purpose
        pdf = await frontend_client.get(result.json()["payment_url"], headers=owner)
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
        assert "no-store" in pdf.headers["cache-control"]
        with pymupdf.open(stream=pdf.content, filetype="pdf") as document:
            assert len(document) == 1 and str(document[0].get_text()).count(number) == 2
            assert purpose in " ".join(str(document[0].get_text()).splitlines())
        order = await LegalRecord.get("order:" + str(body["quote_id"]))
        assert order and order.purpose == "order"
        records = await frontend_client.get(f"{API}/documents", headers=owner)
        entry = _copy_for(records.text, str(body["digest"]))
        assert verify_export(entry, order.digest, invoice=pdf.content) == (order.digest,)
        contract = parse_json_object(copy.text)
        assert verify_export([entry, contract], order.digest, invoice=pdf.content) == (order.digest, agreement.receipt.digest)
        assert isinstance(contract["record"], str)
        altered = contract["record"] + " "
        unrelated = {**contract, "record": altered, "sha256": hashlib.sha256(altered.encode()).hexdigest()}
        with pytest.raises(ValueError, match="does not belong"):
            _ = verify_export([entry, unrelated], order.digest, invoice=pdf.content)
        with pytest.raises(ValueError):
            _ = verify_export(entry, order.digest, invoice=pdf.content + b" ")
        assert isinstance(entry["record"], str)
        original = parse_json_object(entry["record"])
        data = require_json_object(original["data"])
        for mismatch in ({"confirmation": {**body, "method": "card"}}, {"session": "other"},
                         {"received_at": format_instant(utcnow() + timedelta(days=1))},
                         {"transaction_id": "LX-" + "0" * 32}, {"invoice": None}):
            content = json.dumps({**original, "data": {**data, **mismatch}})
            with pytest.raises(ValueError):
                _ = verify_export({**entry, "record": content, "sha256": hashlib.sha256(content.encode()).hexdigest()})
        archive = await LegalRecord.get("invoice:" + number)
        assert archive and archive.digest == require_json_object(data["invoice"])["archive_sha256"]
        assert b64decode(str(archive.verified_data()["pdf"]), validate=True) == pdf.content
        for reader in (admin, owner):
            downloaded = await frontend_client.get(result.json()["payment_url"], headers=reader)
            assert downloaded.status_code == 200 and downloaded.content == pdf.content
        denied = await frontend_client.get(result.json()["payment_url"], headers=auth_headers)
        assert denied.status_code in (403, 404)
        return number, body

    number, original_request = await create()
    other, _ = await create()
    assert number != other
    ledger = "/frontend/api/platform-billing/transactions"
    assert (await frontend_client.post(ledger, headers=owner, json={})).status_code in (403, 404)
    result = await frontend_client.post(ledger, headers=admin, json={"provider":"invoice", "reference":number})
    assert result.status_code == 200, result.text
    assert result.json()["items"][0]["status"] == "pending"
    for purpose, count in ((f"Оплата по счету {number.lower()}. Без НДС", 1),
                           (f"{number} {other}", 0), (f"{number}A", 0)):
        rows = await frontend_client.post(ledger, headers=admin, json={"reference": purpose})
        assert rows.status_code == 200 and rows.json()["total"] == count, rows.text
    match = {"reference": f"Оплата {number.lower()} по договору", "amount": 527.14, "operation": "bank-" + unique_id, "number": number,
             "payer_inn": "1234567890", "confirmed": True}
    incoming = StatementTransfer(
        day=utcnow().date(), currency="RUB", amount_kopecks=52714, payer_inn="1234567890",
        reference=str(match["reference"]), operation=str(match["operation"]),
    )
    for change, expected in (
        ({}, "awaiting_system"), ({"amount_kopecks": 52713}, "short_payment"),
        ({"amount_kopecks": 52715}, "overpayment"), ({"payer_inn": ""}, "payer_mismatch"),
        ({"currency": "USD"}, "wrong_currency"), ({"reference": ""}, "missing_or_ambiguous_invoice"),
        ({"reference": f"{number} {other}"}, "missing_or_ambiguous_invoice"),
    ):
        result_row, = await check_transfers([incoming.model_copy(update=change)])
        assert result_row.outcome == expected
    for extra, expected in ((incoming, "duplicate_operation"),
                            (incoming.model_copy(update={"operation": "other"}), "multiple_transfers")):
        checks = await check_transfers([incoming, extra])
        assert [c.outcome for c in checks] == [expected, expected]
    settle = ledger + "/reconcile"
    proof = f"{ledger}/{number}/confirmation"
    assert (await frontend_client.get(proof, headers=admin)).status_code == 409
    # An unconfirmed transfer must not create either a posting or a settlement receipt.
    unconfirmed = await frontend_client.post(settle, headers=admin, json={**match, "confirmed": False})
    assert unconfirmed.status_code == 409 and not await LegalRecord.get("settled:" + number)
    assert (await frontend_client.post(settle, headers=owner, json=match)).status_code in (403, 404)
    for invalid in ({"amount": 527.15}, {"payer_inn": "9999999999"},
                    {"reference": other}, {"reference": f"{number} {other}"}, {"reference": number + "A"}):
        assert (await frontend_client.post(settle, headers=admin, json={**match, **invalid})).status_code == 409
    unchanged = await Company.get(company.company_id)
    assert unchanged and unchanged.balance == company.balance
    results = await asyncio.gather(*(frontend_client.post(settle, headers=admin, json=match) for _ in range(2)))
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    assert sorted(r.json()["applied"] for r in results) == [False, True]
    duplicate = await frontend_client.post(settle, headers=admin, json={**match, "number": other, "reference": other})
    assert duplicate.status_code == 409, duplicate.text
    updated = await Company.get(company.company_id)
    assert updated and updated.balance == company.balance + Decimal("527.14")
    assert duplicate.json()["error_code"] == "invoice_claimed"
    claimed, = await check_transfers([incoming.model_copy(update={"reference": other})])
    assert claimed.outcome == "operation_claimed"
    purpose_changed, = await check_transfers([incoming.model_copy(update={"reference": number})])
    assert purpose_changed.outcome == "purpose_changed"
    changed = await frontend_client.post(settle, headers=admin, json={**match, "reference": number})
    assert changed.status_code == 409 and changed.json()["error_code"] == "invoice_mismatch", changed.text
    repeated = await frontend_client.post(settle, headers=admin, json={**match, "reference": f"  {incoming.reference}  "})
    assert repeated.status_code == 200 and repeated.json()["applied"] is False
    unchanged = await Company.get(company.company_id)
    assert unchanged and unchanged.balance == updated.balance and unchanged.balance_version == updated.balance_version
    control = RegisterControl(
        provider=unique_id, terminal="T1", first=incoming.day, last=incoming.day, zero_days=frozenset({incoming.day}),
        rows=0, gross=0, net=0, statement={}, incoming_rows=1, incoming_gross=52714,
    )
    assert (await reconcile_registers(control, [])).control_errors == ["missing_incoming_statement"]
    statement_path = tmp_path / "incoming.json"
    _ = statement_path.write_text(f"[{incoming.model_dump_json()}]")
    report = await reconcile_registers(control, [], incoming=statement_path)
    assert not report.control_errors and report.incoming_sha256
    assert len(report.incoming) == 1 and report.incoming[0].outcome == "matched"
    assert incoming.payer_inn not in report.model_dump_json() and incoming.reference not in report.model_dump_json()
    invalid = control.model_copy(update={"incoming_gross": 52713})
    assert (await reconcile_registers(invalid, [], incoming=statement_path)).control_errors == ["incoming_totals"]
    replay = await frontend_client.post(path, headers=owner, json=original_request)
    assert replay.status_code == 200, replay.text
    assert replay.json()["transaction_id"] == number and replay.json()["status"] == "success"
    assert replay.json().get("payment_purpose") is None
    archived = await LegalRecord.get("invoice:" + number)
    assert archived
    original_pdf = await frontend_client.get(replay.json()["payment_url"], headers=owner)
    assert original_pdf.status_code == 200
    assert b64decode(str(archived.verified_data()["pdf"]), validate=True) == original_pdf.content
    settlement = await LegalRecord.get("settled:" + number)
    assert settlement and settlement.actor_id == system_user_id
    audit = settlement.verified_data()
    assert audit["reference_sha256"] == hashlib.sha256(str(match["reference"]).encode()).hexdigest()
    assert audit["operation"] == str(match["operation"]).upper()
    assert str(match["reference"]) not in settlement.body
    for reader in (auth_headers, owner):
        assert (await frontend_client.get(proof, headers=reader)).status_code in (403, 404)
    proof_file = await frontend_client.get(proof, headers=admin)
    assert proof_file.status_code == 200 and "no-store" in proof_file.headers["cache-control"]
    assert f'{number}.json' in proof_file.headers["content-disposition"]
    package = parse_json_object(proof_file.text)
    assert package["settlement"] == settlement.body
    assert verify_export([package, parse_json_object(copy.text)], settlement.digest, invoice=original_pdf.content) == (
        settlement.digest, agreement.receipt.digest,
    )
    with pytest.raises(ValueError, match="Missing workspace contract"):
        _ = verify_export([package])
    proof_json, contract_json, invoice_pdf = (tmp_path / name for name in ("payment.json", "contract.json", "invoice.pdf"))
    _ = proof_json.write_bytes(proof_file.content)
    _ = contract_json.write_bytes(copy.content)
    _ = invoice_pdf.write_bytes(original_pdf.content)
    with monkeypatch.context() as cli:
        cli.setattr(sys, "argv", [
            "legal_evidence", "--copy", str(proof_json), "--invoice", str(invoice_pdf),
            "--contract", str(contract_json), "--reference", settlement.digest,
        ])
        verify_command()
        _ = invoice_pdf.write_bytes(original_pdf.content + b" ")
        with pytest.raises(SystemExit, match="Проверка не пройдена"):
            verify_command()
        _ = invoice_pdf.write_bytes(original_pdf.content)
        _ = contract_json.write_bytes(proof_file.content)
        with pytest.raises(SystemExit, match="Проверка не пройдена"):
            verify_command()
    for change in ({"amount_kopecks": 52715}, {"number": other}, {"payer_inn": "9999999999"},
                   {"order_sha256": "a" * 64}, {"channel": "other"}, {"operation": ""}):
        body = json.dumps({**parse_json_object(settlement.body), "data": {**audit, **change}})
        with pytest.raises(ValueError, match="Settlement"):
            _ = verify_export({**package, "settlement": body, "settlement_sha256": hashlib.sha256(body.encode()).hexdigest()})
    with pytest.raises(ValueError):
        _ = verify_export({**package, "settlement": None}, settlement.digest)
    with pytest.raises(ValueError):
        _ = verify_export(package, settlement.digest, invoice=original_pdf.content + b" ")
    for operation in (str(match["operation"]).lower(), str(match["operation"]).upper()):
        lookup = await frontend_client.post(ledger, headers=admin, json={"reference": operation})
        assert lookup.status_code == 200 and lookup.json()["total"] == 1
        assert lookup.json()["items"][0]["transaction_id"] == number
    assert not await LegalRecord.get("settled:" + other)

    # The same contract also enables cards, without registering any external documents.
    init: list[JsonObject] = []
    payment_id = "card" + unique_id[:14]

    async def simulate_init(_self: TinkoffProvider, method: str, fields: JsonObject) -> JsonObject:
        assert method == "Init"
        init.append(fields)
        return {"Success": True, "PaymentId": payment_id, "PaymentURL": "https://bank.invalid/test"}

    monkeypatch.setattr(TinkoffProvider, "_post_json", simulate_init)
    card = {"method": "card", "amount": 110.25}
    terms = get_settings().payment_providers.receipt
    assert terms == ReceiptTerms(name="Пополнение баланса", method="full_prepayment", subject="service", tax="none")
    proposal = await frontend_client.post(path + "/quote", headers=owner, json=card)
    assert proposal.status_code == 200, proposal.text
    quote = PaymentQuote.model_validate_json(proposal.text)
    command = {**card, "quote_id": quote.quote_id, "digest": quote.digest, "confirmed": True}
    changed_method = await frontend_client.post(path, headers=owner, json={**command, "method": "invoice"})
    assert changed_method.status_code == 403
    response = await frontend_client.post(path, headers=owner, json=command)
    assert response.status_code == 200, response.text
    assert len(init) == 1
    receipt = require_json_object(init[0]["Receipt"])
    assert receipt["CustomerInn"] == "1234567890" and receipt["Customer"] == "ООО «Маяк»"
    assert receipt["Items"] == [{
        "Name": terms.name, "Price": 11025, "Quantity": 1, "Amount": 11025,
        "Tax": terms.tax, "PaymentMethod": terms.method, "PaymentObject": terms.subject,
    }]
    transaction_id = response.json()["transaction_id"]
    notice: JsonObject = {
        "TerminalKey": bank.config.terminal_key, "OrderId": transaction_id, "Success": True,
        "Status": "CONFIRMED", "PaymentId": payment_id, "ErrorCode": "0", "Amount": 11025,
    }
    notice["Token"] = compute_tinkoff_token(notice, bank.config.password)
    for _ in range(2):
        result = await frontend_client.post("/frontend/api/v1/payments/webhook/" + bank.registry_name, json=notice)
        assert result.status_code == 200 and result.text == "OK"
    balance = await Company.get(company.company_id)
    assert balance and balance.balance == company.balance + Decimal("637.39")
    combined = await frontend_client.post(ledger, headers=admin, json={"status": "success"})
    assert combined.status_code == 200, combined.text
    rows = {r["transaction_id"]: r for r in combined.json()["items"]}
    assert rows[number]["provider"] == "invoice" and rows[transaction_id]["provider"] == "tinkoff"
    assert rows[number]["company_id"] == rows[transaction_id]["company_id"] == company.company_id
    assert rows[transaction_id]["operation"] == payment_id
    by_operation = await frontend_client.post(ledger, headers=admin, json={"provider": "tinkoff", "reference": payment_id})
    assert by_operation.json()["items"] == [rows[transaction_id]]
    # The bank can deliver a later return more than once, even after the checkout is closed.
    for status, amount, expected, delta in (
        ("PARTIAL_REFUNDED", 2500, "review", 110.25),
        ("REFUNDED", 11025, "refunded", 0.0),
        ("REFUNDED", 11025, "refunded", 0.0),
        ("CONFIRMED", 11025, "refunded", 0.0),
    ):
        notice.update(Status=status, Amount=amount)
        notice["Token"] = compute_tinkoff_token(notice, bank.config.password)
        result = await frontend_client.post("/frontend/api/v1/payments/webhook/" + bank.registry_name, json=notice)
        assert result.status_code == 200 and result.text == "OK"
        current = await Company.get(company.company_id)
        assert current and current.balance == company.balance + Decimal("527.14") + Decimal(str(delta))
        history = await frontend_client.post(ledger, headers=admin, json={"reference": transaction_id})
        assert history.json()["items"][0]["status"] == expected


async def test_invoice_rollback_and_acquiring_isolation(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    unique_id: str,
) -> None:
    domain = "linnex.io"
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    company = workspace.company
    assert company.owner_user_id
    owner = {"Authorization": f"Bearer {workspace.token}", "Host": f"{company.subdomain}.{domain}"}
    body = await checkout_request(frontend_client, owner, 170.25, "invoice")
    quote = str(body["quote_id"])
    number = "LX-" + quote.upper()
    # Cause the final INSERT to fail after the file and order have been written.
    conflict = await PaymentTransaction.reserve(PaymentTransaction(
        transaction_id=number, company_id=company.company_id, user_id=company.owner_user_id,
        amount=Decimal(180), payment_provider=PaymentProviderType.INVOICE,
    ))
    response = await frontend_client.post("/frontend/api/billing/topup", json=body, headers=owner)
    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "order_in_progress"
    assert await LegalRecord.get("order:" + quote) is None
    assert await LegalRecord.get("invoice:" + number) is None
    assert await LegalRecord.get(quote) is None
    assert await PendingProposal.get(quote) is not None
    assert await PaymentTransaction.delete_by_id(conflict.transaction_id)
    issued = await frontend_client.post("/frontend/api/billing/topup", json=body, headers=owner)
    assert issued.status_code == 200 and issued.json()["transaction_id"] == number
    assert await PendingProposal.get(quote) is None
    assert await LegalRecord.get(quote) is not None
    stored = await frontend_di.payment_service.get_transaction(number)
    assert stored and stored.amount == 170.25
    with pytest.raises(ValueError, match="invoice number"):
        _ = await frontend_di.payment_service.get_transaction(number[:-1])
    assert stored not in await PaymentTransaction.due_for_reconciliation_by_due_at_asc(stored.company_id, stored.created_at, 50)
    with pytest.raises(ValueError, match="acquiring sync"):
        _ = await frontend_di.payment_service.apply_sync_operation(stored, PaymentSyncOperation(
            transaction_id=number, operation_id=unique_id, amount=stored.amount, status=PaymentStatus.SUCCESS,
        ))
    current = await Company.get(company.company_id)
    assert current and current.balance == company.balance
    pending = await PaymentTransaction.by_transaction_id(number)
    assert pending and pending.status == PaymentStatus.PENDING and not pending.balance_applied


async def test_one_statement_entry_cannot_fund_two_invoices_concurrently(
    frontend_client: AsyncClient, auth_headers: dict[str, str], auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    domain = "linnex.io"
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    company = workspace.company
    owner = {"Authorization": f"Bearer {workspace.token}", "Host": f"{company.subdomain}.{domain}"}
    endpoint = "/frontend/api/platform-billing/transactions/reconcile"
    bank = "transfer-" + unique_id
    statements: list[JsonObject] = []
    for operation in (bank.upper(), bank.lower()):
        quote = await checkout_request(frontend_client, owner, 190.03, "invoice")
        response = await frontend_client.post("/frontend/api/billing/topup", headers=owner, json=quote)
        assert response.status_code == 200, response.text
        number = response.json()["transaction_id"]
        statements.append({
            "number": number, "reference": response.json()["payment_purpose"], "amount": 190.03,
            "payer_inn": "1234567890", "operation": operation, "confirmed": True,
        })
    assert statements[0]["number"] != statements[1]["number"]
    results = await asyncio.gather(*(
        frontend_client.post(endpoint, headers=auth_headers_system, json=statement) for statement in statements
    ))
    assert sorted(result.status_code for result in results) == [200, 409], [result.text for result in results]
    for statement, result in zip(statements, results, strict=True):
        number = str(statement["number"])
        settlement = await LegalRecord.get("settled:" + number)
        transaction = await PaymentTransaction.by_transaction_id(number)
        assert transaction
        if result.status_code == 409:
            assert result.json()["error_code"] == "invoice_claimed"
            assert not settlement and transaction.status == PaymentStatus.PENDING
            assert not transaction.balance_applied and transaction.external_payment_id is None
        else:
            assert settlement and settlement.verified_data()["operation"] == bank.upper()
            assert transaction.balance_applied and transaction.status == PaymentStatus.SUCCESS
    credited = await Company.get(company.company_id)
    assert credited and credited.balance == company.balance + Decimal("190.03")


async def test_proposal_retention_skips_inflight_and_preserves_receipts(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    domain = "linnex.io"
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    company = workspace.company
    original = (await agreement_for(company)).original
    owner = {"Authorization": f"Bearer {workspace.token}", "Host": f"{company.subdomain}.{domain}"}
    slug = f"expire-{unique_id}"[:46]
    issued_before_expiry = utcnow() - timedelta(hours=1)
    with monkeypatch.context() as frozen:
        frozen.setattr("core.models.identity_models.legal_record.utcnow", lambda: issued_before_expiry)
        draft: JsonObject = {"name": "Test", "slug": slug}
        party: JsonObject = {"kind": "company", "authority": "director", "registered_name": "ООО Пример", "inn": "1234567890"}
        acceptance_data = await acceptance(frontend_client, auth_headers, "companies", {"draft": draft, "party": party})
        abandoned: JsonObject = {"draft": draft, "confirmation": {**acceptance_data, "authorized": True}}
        quote = await checkout_request(frontend_client, owner, 170.25, "invoice")
    offer_id = str(require_json_object(abandoned["confirmation"])["offer_id"])
    quote_id = str(quote["quote_id"])
    current = await checkout_request(frontend_client, owner, 170.25, "invoice")
    assert (await frontend_client.post(API, headers=auth_headers, json=abandoned)).status_code == 409
    billing = "/frontend/api/billing/topup"
    assert (await frontend_client.post(billing, headers=owner, json=quote)).status_code == 409
    assert await PendingProposal.get(offer_id) and await PendingProposal.get(quote_id)
    locked = asyncio.Event()
    release = asyncio.Event()

    async def hold_offer() -> None:
        async with atomic(using="shared"):
            assert await PendingProposal.lock_original(offer_id)
            locked.set()
            await release.wait()

    async with asyncio.TaskGroup() as group:
        _ = group.create_task(hold_offer())
        await asyncio.wait_for(locked.wait(), timeout=5)
        try:
            assert await asyncio.wait_for(PendingProposal.purge_expired_by_expires_at_and_proposal_id_asc(), timeout=5) >= 1
            assert await PendingProposal.get(offer_id)
            assert not await PendingProposal.get(quote_id)
        finally:
            release.set()
    assert await PendingProposal.purge_expired_by_expires_at_and_proposal_id_asc() >= 1
    assert not await PendingProposal.get(offer_id)
    assert await PendingProposal.get(str(current["quote_id"]))
    assert (await frontend_client.post(API, headers=auth_headers, json=abandoned)).status_code == 403
    assert (await frontend_client.post(billing, headers=owner, json=quote)).status_code == 403
    assert await Company.by_subdomain(slug) is None
    assert not await PaymentTransaction.by_transaction_id("LX-" + quote_id.upper())
    for key in (offer_id, quote_id, "accepted:" + offer_id, "order:" + quote_id):
        assert await LegalRecord.get(key) is None
    assert (await agreement_for(company)).original.body == original.body
    assert (await frontend_client.post(billing, headers=owner, json=current)).status_code == 200
