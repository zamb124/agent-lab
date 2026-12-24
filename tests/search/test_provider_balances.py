"""Balance isolation across failures, tenant overrides and key rotation."""

from datetime import timedelta

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from apps.search.config import SearchIntegrationConfig
from apps.search.services.provider_balances import search_sources
from core import provider_balances
from core.clients.redis_client import RedisClient
from core.provider_balances import BalanceSource, ProviderBalanceStore
from tests.fixtures.emulators import EmulatorServer


@pytest.mark.asyncio
async def test_search_account_snapshot(platform_redis_client: RedisClient, emulator_server: EmulatorServer) -> None:
    store = ProviderBalanceStore(platform_redis_client)
    key = "platform:provider_balances:search"
    gate = f"{key}:collecting"
    app = FastAPI()
    status = 200
    calls: list[str] = []

    @app.get("/{path:path}")
    async def usage(path: str, request: Request) -> JSONResponse:
        calls.append(path)
        if path == "account":
            assert request.headers["x-api-key"] == "serper-test"
            return JSONResponse({"balance": False})
        assert request.headers["authorization"].startswith("Bearer ")
        if path == "usage":
            return JSONResponse({"account": {"plan_limit": 1500, "plan_usage": 121}, "key": {"limit": 1}})
        assert path == "v1/credits/balance"
        return JSONResponse({"balance": 0, "email": "private"}, status_code=status)

    with emulator_server.serve(app) as origin:
        config = SearchIntegrationConfig()
        config.serper.base_url = config.linkup.base_url = config.tavily.base_url = origin
        config.serper.api_key = "serper-test"
        config.linkup.api_key = config.tavily.api_key = "sample-key"
        config.tinyfish.api_key = "wallet-test"
        sources = search_sources(config)
        wallet = sources["tinyfish"]
        assert isinstance(wallet, BalanceSource)
        assert wallet.parse(b'{"available_balance":"-1.25","currency":"USD"}').amount == "-1.25"
        config.tinyfish.enabled = False
        for name in (gate, key):
            _ = await platform_redis_client.delete(name)
        with pytest.raises(ValueError, match="system schedule"):
            await store.scheduled_refresh("search", search_sources(config), "other", "schedule")
        assert await store.refresh("search", search_sources(config)) == 2
        assert await store.refresh("search", search_sources(config)) is None
        assert sorted(calls) == ["account", "usage", "v1/credits/balance"]
        snapshot = await store.snapshot()
        assert all(hidden not in snapshot.model_dump_json() for hidden in ("private", "sample-key", "revision"))
        rows = {row.provider: row for row in snapshot.items}
        assert rows["tavily"].balance and rows["tavily"].balance.amount == "1379"
        assert rows["serper"].status == "unavailable"
        assert rows["linkup"].balance and rows["linkup"].balance.amount == "0"
        now = provider_balances.utcnow()
        with pytest.MonkeyPatch.context() as time:
            time.setattr(provider_balances, "utcnow", lambda: now + timedelta(minutes=31))
            stale = next(item for item in (await store.snapshot()).items if item.provider == "linkup")
            assert stale.status == "stale" and stale.balance == rows["linkup"].balance
            time.setattr(provider_balances, "utcnow", lambda: now + timedelta(days=1))
            expired = next(item for item in (await store.snapshot()).items if item.provider == "linkup")
            assert expired.balance is None and expired.measured_at is None
        status = 403
        _ = await platform_redis_client.delete(gate)
        assert await store.refresh("search", search_sources(config)) == 1
        linkup = next(item for item in (await store.snapshot()).items if item.provider == "linkup")
        assert linkup.status == "denied" and linkup.measured_at == rows["linkup"].measured_at
        assert linkup.balance == rows["linkup"].balance
        config.linkup.api_key = "rotated"
        _ = await platform_redis_client.delete(gate)
        assert await store.refresh("search", search_sources(config)) == 1
        assert next(item for item in (await store.snapshot()).items if item.provider == "linkup").balance is None
        for name in (gate, key):
            _ = await platform_redis_client.delete(name)


def test_company_search_never_inherits_platform_accounts() -> None:
    from apps.search.services.provider_balances import company_search_accounts
    from core.ai.company_settings import encrypt_secret
    from core.models.identity_models import Company

    company = Company(company_id="byok", name="Tenant", metadata={"search_providers": {
        "tavily": {"credential_source": "company", "api_key_encrypted": encrypt_secret("personal")},
        "linkup": {"credential_source": "company", "api_key_encrypted": encrypt_secret("private"),
                   "base_url": "https://example.org"},
        "serper": {"credential_source": "platform"},
    }})
    accounts = company_search_accounts(company)
    assert set(accounts) == {"tavily", "linkup"}
    assert accounts["linkup"].source == "unsupported"
    assert isinstance(accounts["tavily"].source, BalanceSource)
