"""SYSTEM approval, live key rotation, cache invalidation and cross-replica quota."""

import asyncio
from datetime import timedelta

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from core.ai.free_pool import PlatformFreeModelRecord
from core.ai.free_spend import free_connection_revision, free_spend_policies
from core.ai.models import FreeProviderApproval
from core.billing.router import FreeQuotaExceeded
from core.config.models import GroqProviderConfig, ZeroSpendApproval
from core.db.advisory_lock import session_advisory_lock
from core.utils.time import utcnow
from tests.fixtures.llm_runtime import emulated_model_policy
from tests.fixtures.platform_redis_stores import FreeCatalog
from tests.fixtures.router_billing import AGE, admission, admit, free_turn, service

_PATH = "/frontend/api/platform/llm-model-scores"
_PROVIDER = "groq"


@pytest.mark.asyncio
async def test_only_system_administrators_can_change_free_spend(
    frontend_client: AsyncClient, auth_headers_company2, auth_headers_system_user2,
) -> None:
    for auth in (auth_headers_company2, auth_headers_system_user2):
        response = await frontend_client.put(
            _PATH + "/spend", headers=auth,
            json={"provider": _PROVIDER, "version": "0" * 64, "confirmation": None},
        )
        assert response.status_code == 403


@pytest.mark.asyncio
async def test_system_free_spend_lifecycle(
    frontend_client: AsyncClient, frontend_app: FastAPI, frontend_di: FrontendDi, auth_headers_system, platform_free_cache_key: str,
    system_user_id: str, unique_id: str, monkeypatch: pytest.MonkeyPatch, free_catalog: FreeCatalog,
) -> None:
    cache = frontend_di.platform_free_models_cache
    llm = frontend_di.llm
    key = f"emulated-platform-key-{unique_id}"
    account = GroqProviderConfig(api_key=key, base_url="https://api.groq.com/openai/v1")
    monkeypatch.setattr(llm, "groq", account)
    # The ASGI service owns its settings independently of the pytest process.
    monkeypatch.setattr(frontend_app.state.settings.proxy, "router", emulated_model_policy())
    pool = llm.platform_free_pool
    monkeypatch.delitem(pool.quotas, _PROVIDER, raising=False)
    monkeypatch.delitem(pool.zero_spend, _PROVIDER, raising=False)
    model = PlatformFreeModelRecord(
        provider=_PROVIDER, id=unique_id, score=12, context_length=8192,
        supported_parameters=(), input_modalities=("text",), output_modalities=("text",),
        free_reason="account_free_tier",
    )
    await free_catalog.seed(model)

    async def diagnostics():
        response = await frontend_client.get(_PATH, headers=auth_headers_system)
        assert response.status_code == 200 and key not in response.text
        assert free_connection_revision(llm, _PROVIDER) not in response.text
        return next(p["diagnostics"] for p in response.json()["providers"] if p["provider"] == _PROVIDER)

    async def decide(version, confirmation, provider=_PROVIDER):
        return await frontend_client.put(
            _PATH + "/spend", headers=auth_headers_system,
            json={"provider": provider, "version": version, "confirmation": confirmation},
        )

    # Other integration tests also charge Groq's sliding account window. Only the
    # fresh project's limit should be reachable in this policy lifecycle test.
    limits = {"requests_per_minute": 1000, "requests_per_day": 10000, "project_requests_per_minute": 1}
    approval = {
        "hard_limit_verified": True, "valid_until": (utcnow() + timedelta(hours=2)).isoformat(), "quota": limits,
    }
    async with session_advisory_lock(frontend_di.database.shared_url, "tests:free_spend", _PROVIDER, wait_timeout=60):
        assert await FreeProviderApproval.get(_PROVIDER) is None
        try:
            before = await diagnostics()
            assert before["spend"] == "unconfirmed" and before["key_count"] == 1
            assert before["quota_required"] and not before["managed"]
            version = before["version"]
            for invalid in (
                {"hard_limit_verified": False}, {"valid_until": utcnow().isoformat()}, {"quota": None},
            ):
                assert (await decide(version, {**approval, **invalid})).status_code == 400
            for malformed in (
                {"hard_limit_verified": 1}, {"valid_until": "2032-03-04T00:00:00"},
                {"quota": {**limits, "project_requests_per_minute": limits["requests_per_minute"] + 1}},
                {"revision": "0" * 64},
            ):
                assert (await decide(version, {**approval, **malformed})).status_code == 422
            assert (await decide(version, approval, "inference")).status_code == 400
            account.api_keys = ["additional-account"]
            assert (await decide(version, approval)).status_code == 400
            assert await FreeProviderApproval.get(_PROVIDER) is None
            account.api_keys = None
            results = await asyncio.gather(decide(version, approval), decide(version, approval))
            assert sorted(r.status_code for r in results) == [200, 400]
            current = await diagnostics()
            assert current["spend"] == "confirmed" and current["quota"] == limits
            assert current["route"] == "direct" and current["eligible"] >= 1
            assert current["version"] != version
            replica = llm.model_copy(deep=True)
            assert unique_id in {row.id for row in await cache.available_records(replica)}
            quota = (await free_spend_policies(replica))[_PROVIDER].quota
            assert quota and quota.model_dump() == limits
            owner = await admission(system_user_id)
            _ = await admit(service(), free_turn(owner, _PROVIDER, quota, project=unique_id), max_age=AGE)
            with pytest.raises(FreeQuotaExceeded):
                _ = await admit(service(), free_turn(owner, _PROVIDER, quota, project=unique_id), max_age=AGE)
            _ = await admit(service(), free_turn(owner, _PROVIDER, quota, project=f"other-{unique_id}"), max_age=AGE)
            account.api_keys = ["rotated-key"]
            assert (await diagnostics())["spend"] == "changed"
            assert unique_id not in {row.id for row in await cache.read_records(llm)}
            assert (await decide(current["version"], approval)).status_code == 400
            account.api_keys = None
            assert (await decide(current["version"], None)).status_code == 200
            assert (await decide(current["version"], approval)).status_code == 400
            assert (await decide(version, approval)).status_code == 400
            assert (await diagnostics())["spend"] == "unconfirmed"
            assert unique_id not in {row.id for row in await cache.read_records(replica)}
            stored = await FreeProviderApproval.get(_PROVIDER)
            assert stored and stored.valid_until is None and stored.actor_id and stored.quota is None
            monkeypatch.setitem(pool.zero_spend, _PROVIDER, ZeroSpendApproval(
                revision=free_connection_revision(llm, _PROVIDER), valid_until=utcnow(),
            ))
            managed = await diagnostics()
            assert managed["managed"] and managed["spend"] == "expired"
            assert (await decide(managed["version"], approval)).status_code == 400
        finally:
            _ = await FreeProviderApproval.delete_by_id(_PROVIDER)
