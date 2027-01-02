"""Two cold readers, one company budget and the production posting transaction."""

import asyncio
import time
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from itertools import islice
from pathlib import Path
from typing import Literal
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request, Response
from httpx2 import AsyncClient
from httpx2 import Response as Reply
from linnex_native import inference_digest
from oxyde import atomic
from pydantic import SecretStr

from core.ai.inference_contracts import Intent, Permit, json_body
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_routes import RouterDeployment
from core.authz import AuthzService
from core.authz.company_sync import sync_company_member_roles
from core.capabilities.tokens import issue_execution_token, verify_signed_claims
from core.config import ProxyConfig, get_settings
from core.models.balance_entry import BalanceEntry
from core.models.billing_resource_price import BillingResourcePrice
from core.models.identity_models import Company
from core.models.inference_model import InferenceModel
from core.models.payment_models import PaymentProviderType
from core.models.payment_transaction import PaymentTransaction
from core.models.router_operation import RouterOperation
from core.secrets.signing import public_key
from core.utils.time import utcnow
from tests.fixtures.emulators import serve_http
from tests.fixtures.financial import post_test_movement
from tests.fixtures.payments import pending_card, signed_event
from tests.fixtures.test_database_env import TEST_PERMIT_PUBLIC, TEST_ROUTER_CONTROL_TOKEN
from tests.router.client import published_identity, running_router

type Scenario = Literal["holds", "postings", "recovery"]


async def _concurrent_postings(company: Company, client: AsyncClient) -> None:
    tenant = company.company_id
    card = await pending_card(company, amount=Decimal("100.01"))
    invoice = await PaymentTransaction.reserve(PaymentTransaction(
        transaction_id="LX-" + uuid4().hex.upper(), company_id=tenant, user_id=card.user_id,
        amount=Decimal("125.02"), payment_provider=PaymentProviderType.INVOICE,
    ))
    invoice.external_payment_id = "BANK-" + invoice.transaction_id
    invoice.completed_at = utcnow()

    async def confirm_card() -> None:
        reply = await signed_event(client, card, "CONFIRMED")
        assert reply.status_code == 200 and reply.text == "OK"

    async def confirm_invoice() -> None:
        credits = await asyncio.gather(*(
            PaymentTransaction.finalize_credit(invoice.model_copy(), actor_id="operator") for _ in range(3)
        ))
        assert sum(entry is not None for entry in credits) == 1

    async def rollover() -> None:
        assert sum(await asyncio.gather(*(Company.start_billing_period(tenant) for _ in range(3)))) == 1

    _ = await asyncio.gather(rollover(), confirm_invoice(), *(confirm_card() for _ in range(3)))
    _ = await post_test_movement(tenant, Decimal("-0.00000001"))


@pytest.mark.parametrize("scenario", ["holds", "postings", "recovery"])
async def test_shared_budget(
    router_executable: Path, receipt_dsn: str, publication_release: str, system_user_id: str,
    authz_service: AuthzService, control: RouterControl, unused_tcp_port: int, frontend_client: AsyncClient,
    scenario: Scenario,
) -> None:
    tenant = str(uuid4())
    previous = (utcnow().replace(day=1) - timedelta(days=1)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    company = Company(
        company_id=tenant, name="Concurrent billing", owner_user_id=system_user_id,
        members={system_user_id: ["owner"]}, balance=Decimal(10), billing_period_start=previous,
    )
    _ = await Company.set(company)
    await sync_company_member_roles(authz_service, company_id=tenant, user_id=system_user_id, roles=["owner"])
    await BillingResourcePrice.replace_catalog(tenant, {"tts": {"inference": 2.0}})
    env, publisher = published_identity(publication_release, local=scenario != "postings")
    deployment = RouterDeployment(
        service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference",
    )
    access = RouterApplicationAccess(
        authz_service, control, deployment, get_settings().llm, ProxyConfig(),
        catalog_revision=publication_release, publisher=publisher,
    )
    assert await access.publish_local()
    model = f"tts-{uuid4().hex}"
    placement = await InferenceModel.objects.create(instance=InferenceModel(
        model_id=str(uuid4()), api_model_id=model, hf_model_id=f"test/{model}", kind="tts",
        status="ready", generation=uuid4().hex, artifact_revision="test", ready_until=InferenceModel.deadline(),
    ))
    try:
        await _race(router_executable, env, receipt_dsn, company, system_user_id, model, control,
                    unused_tcp_port, frontend_client, scenario)
    finally:
        _ = await placement.delete()


async def _race(
    binary: Path, identity: dict[str, str], dsn: str, company: Company, principal: str, model: str,
    control: RouterControl, port: int, frontend: AsyncClient, scenario: Scenario,
) -> None:
    tenant = company.company_id
    concurrent = scenario == "postings"
    digests: dict[str, str] = {}
    body = json_body({"model": model, "input": "A", "response_format": "wav"})
    mime = "application/json"
    sent: list[str] = []
    release = asyncio.Event()
    dispatched = asyncio.Event()
    replica = FastAPI()

    @replica.get("/health")
    async def health() -> Response:
        return Response(status_code=200)

    @replica.post("/v1/audio/speech")
    async def synthesize(request: Request) -> Response:
        token = request.headers["authorization"].removeprefix("Bearer ")
        permit = verify_signed_claims(token, Permit, public_key(TEST_PERMIT_PUBLIC))
        assert await request.body() == body and permit.intent.company == tenant
        sent.append(permit.intent.attempt)
        if len(sent) >= 5:
            dispatched.set()
        _ = await asyncio.wait_for(release.wait(), timeout=20)
        return Response(content=b"RIFF", media_type="audio/wav", headers={"x-linnex-inference-units": "1"})

    async def post(client: AsyncClient, address: str) -> Reply:
        intent = Intent(
            audience="router.inference", company=tenant, principal=principal, method="audio/speech",
            purpose="execute", units=1, model=model, attempt=uuid4().hex,
            digest=inference_digest(mime, body), exp=int(time.time()) + 60,
        )
        return await client.post(
            address.removesuffix("/v1") + "/internal/inference/v1/audio/speech", content=body,
            headers={"content-type": mime, "authorization": "Bearer " + issue_execution_token(intent)},
        )

    async with (
        serve_http(replica, port) as origin,
        running_router(binary, None, identity=identity, receipt_dsn=dsn, replica=origin, isolate_to=origin) as (first, _),
        running_router(binary, None, identity=identity, receipt_dsn=dsn, replica=origin, isolate_to=origin) as (second, _),
        AsyncClient(trust_env=False, timeout=30) as client,
    ):
        async with asyncio.timeout(6):
            for address in (first, second):
                base = address.removesuffix("/v1")
                while (await client.get(base + "/ready/local")).status_code != 200:
                    await asyncio.sleep(0.05)
                if "ROUTER_PUBLICATION_KEY" not in identity:
                    assert (await client.get(base + "/ready")).status_code == 200
                    for other in ("applications", "turns"):
                        assert (await client.get(base + "/ready/" + other)).status_code == 503
        jobs = [asyncio.create_task(post(client, address)) for address in (first, second) * 50]
        try:
            async with asyncio.timeout(15):
                rejected = [await future for future in islice(asyncio.as_completed(jobs), 95)]
                assert Counter(r.status_code for r in rejected) == {402: 95}
                assert all(r.json()["error"]["code"] == "insufficient_balance" for r in rejected)
                _ = await dispatched.wait()
                assert len(sent) == len(set(sent)) == 5
                before, available, held = await control.billing.subscription_funds(tenant)
                assert (before.balance, available, held) == (10, 0, 10)
                assert before.balance_version == 0
                orders = await RouterOperation.objects.filter(company_id=tenant).all()
                assert len(orders) == 5 and all(op.state == "admitted" and op.held_rub == 2 for op in orders)
                # Changes while the provider runs cannot reprice admitted work.
                await BillingResourcePrice.replace_catalog(tenant, {"tts": {"inference": 3.0}})
                if scenario == "recovery":
                    # The upstream has already accepted the work. Block the final debit
                    # until both processes durably enqueue every receipt for this company.
                    async with atomic(using="shared"):
                        _ = await Company.lock_by_id(tenant)
                        release.set()
                        _ = await asyncio.gather(*jobs)
                        for pending in await RouterOperation.objects.filter(company_id=tenant).all():
                            assert pending.pending_receipt and pending.receipt_proof
                            assert pending.usage_id is None and pending.held_rub == 2
                            digests[pending.operation_id] = sha256(pending.pending_receipt.encode()).hexdigest()
                        assert len(digests) == 5
                else:
                    release.set()
                    if concurrent:
                        await _concurrent_postings(company, frontend)
        finally:
            release.set()
            replies = await asyncio.gather(*jobs)
        assert Counter(reply.status_code for reply in replies) == {(502 if digests else 200): 5, 402: 95}
        if not digests:
            assert {r.headers["x-linnex-attempt"] for r in replies if r.status_code == 200} == set(sent)
    if digests:
        # The model is offline and the previous Router processes are gone.
        _ = await RouterOperation.objects.filter(company_id=tenant).update(receipt_retry_at=utcnow())
        async with (
            running_router(binary, None, identity=identity, receipt_dsn=dsn, replica=origin, isolate_to=origin, rotated=True),
            running_router(binary, None, identity=identity, receipt_dsn=dsn, replica=origin, isolate_to=origin, rotated=True),
            asyncio.timeout(12),
        ):
            while any(item.pending_receipt for item in await RouterOperation.objects.filter(company_id=tenant).all()):
                await asyncio.sleep(0.05)
    final, available, held = await control.billing.subscription_funds(tenant)
    assert held == 0 and available == final.balance == (Decimal("225.02999999") if concurrent else 0)
    orders = await RouterOperation.objects.filter(company_id=tenant).all()
    assert len(orders) == 5 and all(op.state == "settled" and op.charged_rub == 2 and op.held_rub == 0 for op in orders)
    if digests:
        assert {op.operation_id: op.receipt_wire_digest for op in orders} == digests
    history = await BalanceEntry.for_company_by_position_asc(tenant)
    assert [row.position for row in history] == list(range(10 if concurrent else 6))
    assert final.balance_version == history[-1].position
    assert {row.reference for row in history if row.delta == -2} == {op.usage_id for op in orders}
    if concurrent:
        assert Counter(row.kind for row in history) == {"opening": 1, "usage": 6, "tinkoff": 1, "invoice": 1, "period": 1}
    spent = Decimal(0)
    for row in history:
        if row.kind == "period":
            spent = Decimal(0)
        elif row.kind == "usage":
            spent -= row.delta
        assert row.spent_after == spent
    assert final.current_month_spent == spent
    assert not await BalanceEntry.discrepancies_by_company_id_asc(tenant)
