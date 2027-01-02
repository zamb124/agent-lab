"""An external model must keep its admitted tariff after a lost settlement connection."""

import asyncio
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from oxyde import atomic
from pydantic import SecretStr

from core.ai.company_settings import CompanyAIProviders, encrypt_secret
from core.ai.inference import invoke
from core.ai.platform_config import require_ai_platform
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_routes import RouterDeployment
from core.authz import AuthzService
from core.authz.company_sync import sync_company_member_roles
from core.config import ProxyConfig, get_settings
from core.config.models import OpenAIProviderConfig
from core.context import reset_context, set_context
from core.models.balance_entry import BalanceEntry
from core.models.billing_resource_price import BillingResourcePrice
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.models.router_operation import RouterOperation
from core.models.router_turn import RouterTurnPublication
from core.types import JsonObject
from core.utils.time import utcnow
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.router_billing import admission
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN
from tests.router.client import inference_router


@pytest.mark.parametrize("byok", [False, True], ids=["platform", "company"])
async def test_external_units_recover_once(
    router_executable: Path, receipt_dsn: str, emulator_server: EmulatorServer, authz_service: AuthzService,
    control: RouterControl, system_user_id: str, monkeypatch: pytest.MonkeyPatch, byok: bool,
) -> None:
    tenant = (await admission(system_user_id)).company_id
    company = await Company.get(tenant)
    owner = await User.get(system_user_id)
    assert company and owner
    await sync_company_member_roles(authz_service, company_id=tenant, user_id=system_user_id, roles=["owner"])
    await BillingResourcePrice.replace_catalog(tenant, {"embedding": {"*": 0.125}})
    platform = require_ai_platform()
    gateway = RouterApplicationAccess(
        authz_service, control,
        RouterDeployment(service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference"),
        platform.llm, ProxyConfig(),
    )
    accepted = asyncio.Event()
    release = asyncio.Event()
    calls: list[str] = []
    supplier = FastAPI()

    @supplier.post("/v1/embeddings")
    async def embeddings(request: Request) -> JsonObject:
        calls.append(request.headers["authorization"])
        assert await request.json() == {"model": "vectors", "input": ["first", "second"]}
        accepted.set()
        _ = await asyncio.wait_for(release.wait(), 10)
        return {"data": [{"index": 0, "embedding": [1, 0]}, {"index": 1, "embedding": [0, 1]}]}

    auth = set_context(Context(user=owner, active_company=company, channel="test"))
    try:
        with emulator_server.serve(supplier) as origin:
            base = origin + "/v1"
            monkeypatch.setattr(platform.llm, "openai", OpenAIProviderConfig(api_key="platform", base_url=base))
            monkeypatch.setattr(platform.rag.embedding, "provider", "openai")
            monkeypatch.setattr(platform.rag.embedding.api, "model", "vectors")
            monkeypatch.setattr(platform.rag.embedding.api, "base_url", base)
            if pg := platform.rag.providers.get("pgvector"):
                monkeypatch.setattr(pg, "embedding_api_key", "platform")
            if byok:
                profile = CompanyAIProviders.model_validate({"embedding": {
                    "provider": "openai", "base_url": base, "model": "vectors", "dimension": 2,
                    "api_key_encrypted": encrypt_secret("company"),
                }})
                await company.replace_ai_providers(profile.to_metadata_dict())
            async with inference_router(router_executable, origin, gateway, receipt_dsn, tenant=tenant) as (url, _):
                monkeypatch.setattr(get_settings().server, "router_turns_url", url.removesuffix("/v1"))
                payload: JsonObject = {"model": "vectors", "input": ["first", "second"]}
                if not byok:
                    # Even a live company price must not hide an incomplete published tariff.
                    revision = gateway.catalog_revision
                    assert revision
                    incomplete: JsonObject = {"units": {"project": "inference", "rates": {"defaults": {}}}}
                    assert await RouterTurnPublication.publish_local(revision, incomplete)
                    denied = await invoke("embeddings", payload, provider="openai", byok=False, timeout=10)
                    assert denied.status_code == 503 and not calls
                    assert not await RouterOperation.objects.filter(company_id=tenant).exists()
                    assert await gateway.publish_local()
                job = asyncio.create_task(invoke("embeddings", payload, provider="openai", byok=byok, timeout=15))
                try:
                    async with asyncio.timeout(10):
                        while not accepted.is_set():
                            if job.done():
                                reply = job.result()
                                pytest.fail(f"Admission returned {reply.status_code} before supplier accepted")
                            await asyncio.sleep(0.01)
                    async with atomic(using="shared"):
                        _ = await Company.lock_by_id(tenant)
                        release.set()
                        reply = await job
                        assert reply.status_code == 502
                        op, = await RouterOperation.objects.filter(company_id=tenant).all()
                        assert op.pending_receipt and op.receipt_proof and op.usage_id is None
                        assert op.held_rub == (0 if byok else Decimal("0.25"))
                finally:
                    release.set()
                    _ = await asyncio.gather(job, return_exceptions=True)
                if byok:
                    await company.replace_ai_providers({})
                await BillingResourcePrice.replace_catalog(tenant, {"embedding": {"*": 1.0}})
                _ = await RouterOperation.objects.filter(operation_id=op.operation_id).update(receipt_retry_at=utcnow())
                async with asyncio.timeout(12):
                    while True:
                        closed = await RouterOperation.get(op.operation_id)
                        assert closed
                        if not closed.pending_receipt:
                            break
                        await asyncio.sleep(0.05)
                assert closed.state == "settled" and closed.usage_id and closed.held_rub == 0
                assert closed.charged_rub == (0 if byok else Decimal("0.25"))
                assert closed.cost_origin == ("company" if byok else "platform")
                assert not await BalanceEntry.discrepancies_by_company_id_asc(tenant)
                current, available, held = await control.billing.subscription_funds(tenant)
                assert held == 0 and current.balance == available == (10 if byok else Decimal("9.75"))
                assert calls == ["Bearer company" if byok else "Bearer platform"]
    finally:
        reset_context(auth)
