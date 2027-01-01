"""Real proxy sockets and shared storage, with no external provider or paid request."""

import asyncio
import hashlib
import json
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient
from starlette.datastructures import URL
from starlette.responses import Response
from starlette.types import Message, Receive, Scope, Send

from apps.frontend.di import FrontendDi
from core.ai.providers import LLM_PROVIDER_DEFAULT_BASE_URLS
from core.ai.router_access import AdmissionTiming, RouterApplicationAccess
from core.ai.router_control import RouterCall, RouterControl
from core.ai.router_identity import ApplicationIdentity
from core.ai.router_publication import RoutePublisher
from core.billing.router import RouterDelivery, RouterReceipt
from core.config.router_egress import ProviderEgress
from core.db.postgres_service_databases import open_postgres_connection
from core.http.proxy_pool import ProxyPool
from core.http.router_egress import NoRouterProxy, RouterEgress
from core.models.billing_resource_price import BillingResourcePrice
from core.models.company_grant_epoch import CompanyGrantEpoch
from core.models.router_operation import RouterOperation
from core.types import JsonObject, parse_json_object, require_json_object
from core.utils.time import utcnow
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.router_identity import active_router_key
from tests.fixtures.test_database_env import router_identity_env
from tests.router.application import (
    CONTROL,
    CUSTOM,
    KEYS,
    application_identity,
)
from tests.router.client import running_router
from tests.router.egress import ProxyPeer, setup_proxy
from tests.router.load_probe import router_metrics
from tests.router.media import WAV

pytestmark = pytest.mark.usefixtures("openai_chat_deployment")


@pytest.mark.parametrize("mode", ["managed", "byok"])
async def test_admin_changes_network_order_without_changing_key(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    application_url: str, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
    refused_proxy: str, mode: str,
) -> None:
    origin = ProxyPeer(status=200)
    async with await asyncio.start_server(origin.serve, "127.0.0.1", 0) as server:
        endpoint = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1"
        access, secret = await setup_proxy(
            frontend_client, auth_headers, frontend_di, control, mode, [refused_proxy],
            endpoint=endpoint, provider_policy="direct_then_proxy", daily_limit="3",
        )
        monkeypatch.setattr(frontend_di.router_http, "access", access)
        settings = "/frontend/api/settings/ai-providers/network"
        provider = "openai" if mode == "managed" else "custom:lab"

        async def change(expected: str | None, route: str | None, status: int = 200) -> JsonObject:
            response = await frontend_client.put(settings, headers=auth_headers, json={
                "provider": provider, "mode": route, "expected": expected,
            })
            assert response.status_code == status, response.text
            return parse_json_object(response.content)

        body = {"model": "test/chat", "messages": [{"role": "user", "content": "ok"}]}
        async with AsyncClient(base_url=application_url, headers={"authorization": f"Bearer {secret}"},
                               trust_env=False, timeout=20) as client:
            assert (await change(None, "proxy_then_direct"))["active"] == "proxy_then_direct"
            _ = await change(None, "direct", 400)
            response = await client.post("chat/completions", json=body)
            assert response.status_code == 200, response.text
            row = await RouterOperation.get(response.headers["x-request-id"])
            assert row and row.state == "settled" and row.network_path and row.receipt
            assert row.network_path["failed_proxy"] and row.network_path["proxy"] is None
            assert row.receipt["proxy_attempt"] == "replacement" and len(origin.requests) == 1
            _ = await change("proxy_then_direct", "blocked")
            assert (await client.get("models")).json()["data"] == []
            assert (await client.post("chat/completions", json=body)).status_code == 403
            assert len(origin.requests) == 1
            assert (await change("blocked", None))["active"] == "direct_then_proxy"
            assert (await client.get("models")).json()["data"]
            control.egress.policy.providers[provider] = "proxy"
            _ = await change(None, "direct", 400)
            _ = await change(None, "proxy_then_direct", 400)
            denied = await client.post("chat/completions", json=body)
            assert denied.status_code == 503, denied.text
            assert len(origin.requests) == 1


async def test_network_admin_scope(
    frontend_client: AsyncClient, auth_headers_system_user2: dict[str, str], auth_headers: dict[str, str],
    auth_headers_system: dict[str, str],
) -> None:
    settings = "/frontend/api/settings/ai-providers"
    for headers, system in ((auth_headers, False), (auth_headers_system, True)):
        snapshot = await frontend_client.get(settings, headers=headers)
        assert snapshot.status_code == 200
        network = require_json_object(parse_json_object(snapshot.content)["network"])
        assert network["system"] is system
        rows = network["providers"]
        assert isinstance(rows, list)
        names: set[str] = set()
        for row in rows:
            entry = require_json_object(row)
            assert set(entry) == {"provider", "label", "inherited", "override", "active", "choices", "proxy_configured"}
            assert isinstance(entry["proxy_configured"], bool)
            name = entry["provider"]
            assert isinstance(name, str) and name not in names
            names.add(name)
        assert set(LLM_PROVIDER_DEFAULT_BASE_URLS) <= names
    url = f"{settings}/network"
    body = {"provider": "openai", "expected": None, "mode": "blocked"}
    assert (await frontend_client.put(url, headers=auth_headers_system_user2, json=body)).status_code == 403
    for extra in ({"company_id": "system"}, {"mode": "automatic"}, {"expected": "proxy_first"}):
        response = await frontend_client.put(url, headers=auth_headers, json={**body, **extra})
        assert response.status_code == 422
    for provider in ("custom:missing", "unknown", "OpenAI"):
        response = await frontend_client.put(url, headers=auth_headers, json={**body, "provider": provider})
        assert response.status_code == 400


async def test_provider_restrictions_apply_to_catalog_and_send(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    application_url: str, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    peer = ProxyPeer()
    async with await asyncio.start_server(peer.serve, "127.0.0.1", 0) as server:
        working = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        access, secret = await setup_proxy(
            frontend_client, auth_headers, frontend_di, control, "byok", [working], provider_policy="blocked",
        )
        monkeypatch.setattr(frontend_di.router_http, "access", access)
        headers = {"authorization": f"Bearer {secret}"}
        body = {"model": "test/chat", "messages": [{"role": "user", "content": "ok"}]}
        async with AsyncClient(base_url=application_url, trust_env=False, headers=headers, timeout=20) as client:
            assert (await client.get("models")).json()["data"] == []
            assert (await client.post("chat/completions", json=body)).status_code == 403
            control.egress.policy.providers["custom:lab"] = "proxy"
            access.proxy.enabled = False
            assert (await client.get("models")).json()["data"] == []
            assert (await client.post("chat/completions", json=body)).status_code == 403
            access.proxy.enabled = True
            control.egress.policy.providers["custom:lab"] = "direct"
            assert (await client.get("models")).json()["data"]
            assert (await client.post("chat/completions", json=body)).status_code == 503
        assert not peer.requests


@pytest.mark.parametrize(("mode", "status", "provider_policy"), [
    ("managed", 200, None), ("byok", 200, None), ("audio", 200, None),
    ("managed", 429, None), ("managed", 502, None),
    ("managed", 429, "proxy_then_direct"), ("managed", 502, "proxy_then_direct"),
    ("managed", 200, "direct_then_proxy"), ("byok", 200, "direct_then_proxy"),
    ("audio", 200, "direct_then_proxy"), ("managed", 200, "proxy"),
])
async def test_pre_delivery_only(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    admission_gateway: tuple[str, RoutePublisher | None], publication_release: str, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
    refused_proxy: str, mode: str, status: int, provider_policy: ProviderEgress | None,
) -> None:
    peer = ProxyPeer(status, audio=mode == "audio")
    requests = peer.requests
    async with await asyncio.start_server(peer.serve, "127.0.0.1", 0) as server:
        working = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        proxies = [refused_proxy, working] if status == 200 else [working, refused_proxy]
        direct_first = provider_policy == "direct_then_proxy"
        access, secret = await setup_proxy(
            frontend_client, auth_headers, frontend_di, control, mode, [working] if direct_first else proxies,
            provider_policy=provider_policy,
        )
        key = await active_router_key(secret)
        assert key
        planned_url, access.publisher = admission_gateway
        access.catalog_revision = publication_release
        await access.publish_catalog(key.key_id)
        calls: list[bool] = []
        admit = access.admit

        async def record(
            token: str | ApplicationIdentity, call: RouterCall, timing: AdmissionTiming, *, reconnect: bool = False,
        ) -> tuple[RouterOperation, JsonObject]:
            calls.append(reconnect)
            return await admit(token, call, timing, reconnect=reconnect)

        monkeypatch.setattr(access, "admit", record)
        monkeypatch.setattr(frontend_di.router_http, "access", access)
        async with AsyncClient(base_url=planned_url, trust_env=False, timeout=20) as client:
            headers = {"authorization": f"Bearer {secret}", "idempotency-key": "unique"}
            if mode == "audio":
                response = await client.post("audio/transcriptions", headers=headers, data={"model": "test/chat"},
                                             files={"file": ("voice.wav", WAV, "audio/wav")})
            else:
                response = await client.post("chat/completions", headers=headers, json={
                    "model": "test/chat", "messages": [{"role": "user", "content": "ok"}],
                })
        assert response.status_code == status, response.text
        assert calls == ([False] if access.publisher is None else [])
        operation = await RouterOperation.get(response.headers["x-request-id"])
        assert operation and operation.receipt and operation.network_path
        assert len(requests) == 1 and requests[0][0].startswith(b"POST http://127.0.0.1:1/v1/")
        assert secret.encode() not in requests[0][0] and b"upstream" in requests[0][1]
        if mode == "audio":
            body = requests[0][1]
            assert body.count(WAV) == 1 and b"voice.wav" not in body
            assert b'filename="audio.wav"' in body and b"audio/wav" in body
        assert operation.network_path["replacement_grant"]
        assert operation.network_path["can_replace"] is (status != 200)
        assert working not in json.dumps(operation.network_path)
        assert bool(operation.network_path.get("failed_proxy")) == (status == 200 and not direct_first)
        assert bool(operation.network_path.get("failed_direct")) == direct_first
        assert operation.receipt.get("proxy_attempt") == ("replacement" if status == 200 else None)
        assert operation.receipt.get("proxy_connect_us") is not None
        assert operation.state == {200: "settled", 429: "rejected", 502: "reconciliation"}[status]
        assert operation.held_rub == (1 if status == 502 else 0)
        if status == 200:
            assert operation.charged_rub == (Decimal("0.002") if mode == "managed" else 0)
        else:
            assert operation.charged_rub is None and operation.usage_id is None


async def test_withdrawing_spare_before_commit_rolls_back_admission(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi, control: RouterControl,
    planned_url: str, publication_release: str, refused_proxy: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    access, secret = await setup_proxy(
        frontend_client, auth_headers, frontend_di, control, "managed", [refused_proxy, "https://spare.test"],
    )
    key = await active_router_key(secret)
    assert key
    access.catalog_revision = publication_release
    await access.publish_catalog(key.key_id)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    insert = RouterOperation.insert_admission
    reserved: list[str] = []

    async def withdraw(op: RouterOperation) -> None:
        await insert(op)
        assert op.network_path and op.network_path["alternate_proxy"] and op.held_rub == 1
        reserved.append(op.operation_id)
        access.proxy.proxies = [refused_proxy]

    monkeypatch.setattr(RouterOperation, "insert_admission", withdraw)
    async with AsyncClient(base_url=planned_url, trust_env=False, timeout=20) as client:
        response = await client.post("chat/completions", headers={"authorization": f"Bearer {secret}"}, json={
            "model": "test/chat", "messages": [{"role": "user", "content": "ok"}],
        })
    assert response.status_code == 403
    operation_id, = reserved
    assert await RouterOperation.get(operation_id) is None
    assert await RouterOperation.held_for_company(key.company_id) == 0
    current = await active_router_key(secret)
    assert current and current.last_used == key.last_used


@pytest.mark.parametrize(("change", "status"), [
    ("direct", 200), ("revoke", 403), ("rotate", 403), ("epoch", 403), ("republish", 403), ("network", 403),
    ("deadline", 403), ("other_proxy", 403), ("invalid_proof", 403), ("missing", 503),
    ("unauthorized_direct", 503), ("same_proxy", 503), ("claim_race", 403), ("settled", 403), ("direct_revoke", 403),
])
async def test_published_replacement_fences(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi, control: RouterControl,
    planned_url: str, publication_release: str, refused_proxy: str, monkeypatch: pytest.MonkeyPatch,
    change: str, status: int,
) -> None:
    peer = ProxyPeer()
    async with await asyncio.start_server(peer.serve, "127.0.0.1", 0) as server:
        working = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        direct = change == "direct"
        direct_first = change == "direct_revoke"
        network: ProviderEgress | None = "proxy_then_direct" if direct else "direct_then_proxy" if direct_first else None
        access, secret = await setup_proxy(
            frontend_client, auth_headers, frontend_di, control, "managed",
            [refused_proxy] if direct else [working] if direct_first else [refused_proxy, working],
            provider_policy=network,
            endpoint=working + "/v1" if direct else "http://127.0.0.1:1/v1",
        )
        key = await active_router_key(secret)
        assert key
        access.catalog_revision = publication_release
        await access.publish_catalog(key.key_id)
        monkeypatch.setattr(frontend_di.router_http, "access", access)
        issued: list[str] = []
        admit = access.admit

        async def change_after_commit(
            token: str | ApplicationIdentity, call: RouterCall, timing: AdmissionTiming, *, reconnect: bool = False,
        ) -> tuple[RouterOperation, JsonObject]:
            assert isinstance(token, ApplicationIdentity) and token.plan and not reconnect
            op, grant = await admit(token, call, timing)
            issued.append(op.operation_id)
            scope, _, epoch = token.grants.versions[0]
            assert op.network_path and op.held_rub == 1
            proof = grant["replacement_proof"]
            assert isinstance(proof, str) and proof not in json.dumps(op.network_path)
            assert bool(op.network_path.get("proxy")) == (not direct_first)
            assert grant["can_replace_proxy"] is True
            if change == "settled":
                # A cancellation already settled the operation before a delayed claim arrived.
                closed = await control.finish(RouterDelivery(RouterReceipt(
                    operation_id=call.operation_id, outcome="rejected", usage=None,
                    proxy_attempt="not_sent", proxy_connect_failed=True,
                )))
                assert closed.state == "rejected" and closed.held_rub == 0
            elif change in {"revoke", "direct_revoke"}:
                revoked = await frontend_client.delete(f"{KEYS}/{key.key_id}", headers=auth_headers)
                assert revoked.status_code == 200
            elif change == "rotate":
                rotated = await frontend_client.post(
                    f"{KEYS}/{key.key_id}/rotation", headers=auth_headers, json={"mode": "day", "revision": key.revision},
                )
                assert rotated.status_code == 200
            elif change == "epoch":
                await CompanyGrantEpoch.begin_changes({scope})
                await CompanyGrantEpoch.end_changes({scope}, confirmed=True)
            elif change == "republish":
                await access.publish_catalog(key.key_id)
            elif change == "network":
                blocked = await frontend_client.put(
                    "/frontend/api/settings/ai-providers/network", headers=auth_headers,
                    json={"provider": "openai", "mode": "blocked", "expected": None},
                )
                assert blocked.status_code == 200
            elif change == "deadline":
                _ = await RouterOperation.objects.filter(operation_id=op.operation_id).update(
                    created_at=utcnow() - timedelta(minutes=4),
                )
            elif change == "other_proxy":
                grant["alternate"] = {"kind": "proxy", "url": "http://127.0.0.1:1"}
            elif change == "invalid_proof":
                grant["replacement_proof"] = "0" * 64
            elif change == "missing":
                del grant["alternate"]
            elif change == "unauthorized_direct":
                grant["alternate"] = {"kind": "direct"}
                grant["direct_backup"] = True
            elif change == "same_proxy":
                grant["alternate"] = grant["egress"]
            elif change == "claim_race":
                # Two real sessions try the same change. Simulate losing the winning reply.
                alternate = op.network_path["alternate_proxy"]

                async def claim(request: str) -> bool:
                    db = await open_postgres_connection(router_identity_env()["ROUTER_IDENTITY_DSN"], command_timeout=5)
                    try:
                        result = await db.fetchval(
                            "SELECT public.router_claim_replacement($1,$2,$3,$4,$5,$6,$7,$8)",
                            hashlib.sha256(secret.encode()).hexdigest(), op.operation_id, request,
                            publication_release, scope, epoch, proof, alternate,
                        )
                        assert isinstance(result, bool)
                        return result
                    finally:
                        await db.close()

                assert not await claim("0" * 64)
                contenders = await asyncio.gather(claim(call.request_digest), claim(call.request_digest))
                assert sorted(contenders) == [False, True]
            return op, grant

        monkeypatch.setattr(access, "admit", change_after_commit)
        async with AsyncClient(base_url=planned_url, trust_env=False, timeout=20) as client:
            response = await client.post("chat/completions", headers={"authorization": f"Bearer {secret}"}, json={
                "model": "test/chat", "messages": [{"role": "user", "content": "ok"}],
            })
        assert response.status_code == status, response.text
        operation_id, = issued
        op = await RouterOperation.get(operation_id)
        assert op and op.receipt and op.network_path and op.held_rub == 0
        assert op.network_path["can_replace"] is (change not in {"direct", "claim_race"})
        if direct:
            assert len(peer.requests) == 1 and peer.requests[0][0].startswith(b"POST /v1/chat/completions ")
            assert op.receipt["proxy_attempt"] == "replacement" and op.state == "settled"
            assert op.charged_rub == Decimal("0.002") and op.usage_id
        else:
            assert not peer.requests
            unbound = change in {"missing", "same_proxy", "unauthorized_direct"}
            assert op.receipt.get("proxy_attempt") == (None if unbound else "not_sent")
            assert bool(op.receipt.get("proxy_connect_failed")) == (not unbound and not direct_first)
            assert op.state == "rejected" and op.usage_id is None and op.charged_rub is None


@pytest.mark.parametrize("reason", [
    "race", "late_commit", "withdraw", "expired", "revoke", "digest", "rotate", "settled", "removed", "deadline",
])
async def test_replacement_authority(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi, control: RouterControl,
    reason: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.ai.router_access import RouterAccessDenied
    from core.ai.router_identity import InvalidRouterKey
    from core.billing.router import RouterConflictError

    access, secret = await setup_proxy(frontend_client, auth_headers, frontend_di, control,
                                       "managed", ["https://one.test", "https://two.test"])
    call = RouterCall(
        operation_id=uuid4(), request_digest="a" * 64, idempotency_digest=None, endpoint="chat/completions",
        api_version=None, model="test/chat", fields=["model", "messages"], stream=False,
        pricing_dimensions={}, body_bytes=100, max_tokens=None,
    )
    network = uuid4().hex

    def node() -> RouterApplicationAccess:
        replica = RouterControl(
            control.billing, RouterEgress(network, ProxyPool(), control.egress.preference, policy=control.egress.policy),
            max_rate_age=control.max_rate_age,
        )
        return RouterApplicationAccess(access.authz, replica, access.deployment, access.llm, access.proxy.model_copy(deep=True))

    first, second = node(), node()
    original, grant = await first.admit(await application_identity(first, secret), call, AdmissionTiming())
    assert original.held_rub == 1 and grant["can_replace_proxy"] is True
    stale = RouterReceipt(operation_id=call.operation_id, outcome="rejected", usage=None, proxy_connect_failed=True)
    if reason == "late_commit":
        lookup = RouterOperation.receipt_company_id

        async def change_after_lookup(operation_id: str) -> str:
            company_id = await lookup(operation_id)
            _ = await second.admit(await application_identity(second, secret), call, AdmissionTiming(), reconnect=True)
            return company_id

        with monkeypatch.context() as between:
            between.setattr(RouterOperation, "receipt_company_id", staticmethod(change_after_lookup))
            stale = stale.model_copy(update={"proxy_attempt": "not_sent"})
            result = await first.control.finish(RouterDelivery(stale))
        assert result.network_path and result.network_path.get("failed_proxy")
        assert result.state == "rejected" and result.held_rub == 0 and result.usage_id is None
    elif reason == "race":
        for invalid in (
            stale.model_copy(update={"proxy_attempt": "not_sent", "proxy_connect_failed": None}),
            stale.model_copy(update={"proxy_attempt": "replacement"}),
        ):
            with pytest.raises(RouterConflictError):
                _ = await first.control.finish(RouterDelivery(invalid))
        identity = await application_identity(first, secret)
        results = await asyncio.gather(*(worker.admit(identity, call, AdmissionTiming(), reconnect=True)
                                         for worker in (first, second)), return_exceptions=True)
        successes = [item for item in results if isinstance(item, tuple)]
        assert len(successes) == 1
        changed, replacement = successes[0]
        assert changed.reservation_id == original.reservation_id and changed.tariff == original.tariff
        assert replacement == {"operation_id": original.operation_id, "egress": {"kind": "proxy", "url": "https://two.test"}}
        with pytest.raises(RouterConflictError, match="operation_conflict") as conflict:
            _ = await first.control.finish(RouterDelivery(stale))
        assert conflict.value.changed and conflict.value.operation_id == original.operation_id
        stale = stale.model_copy(update={"proxy_attempt": "replacement"})
    else:
        failure = {
            "withdraw": NoRouterProxy, "expired": RouterAccessDenied, "revoke": InvalidRouterKey,
            "digest": RouterAccessDenied, "rotate": RouterConflictError, "settled": RouterConflictError,
            "removed": RouterAccessDenied, "deadline": RouterConflictError,
        }[reason]
        if reason == "withdraw":
            second.proxy.proxies = ["https://ONE.test:443/"]
        elif reason == "expired":
            _ = await RouterOperation.objects.filter(operation_id=original.operation_id).update(
                created_at=utcnow() - timedelta(minutes=4),
            )
        elif reason == "revoke":
            revoked = await frontend_client.delete(f"{KEYS}/{original.principal_id}", headers=auth_headers)
            assert revoked.status_code == 200
        elif reason == "digest":
            call.request_digest = "b" * 64
        elif reason == "rotate":
            second.deployment.routes[0].revision = "rev-2"
        else:
            preference = second.control.egress.preference
            fastest = preference.fastest

            async def change_during_selection(scope: str, routes: list[str], *, reserve_probe: bool) -> list[str] | None:
                selected = await fastest(scope, routes, reserve_probe=reserve_probe)
                if reason == "settled":
                    _ = await first.control.finish(RouterDelivery(stale))
                elif reason == "removed":
                    second.proxy.proxies = ["https://one.test"]
                else:
                    _ = await RouterOperation.objects.filter(operation_id=original.operation_id).update(
                        created_at=utcnow() - timedelta(minutes=4),
                    )
                return selected

            monkeypatch.setattr(preference, "fastest", change_during_selection)
        with pytest.raises(failure):
            _ = await second.admit(await application_identity(second, secret), call, AdmissionTiming(), reconnect=True)
    assert await RouterOperation.held_for_company(original.company_id) == (0 if reason in {"settled", "late_commit"} else 1)
    for worker in (second, first):
        closed = await worker.control.finish(RouterDelivery(stale))
        assert closed.state == "rejected" and closed.held_rub == 0


@pytest.mark.parametrize("paths", [1, 2, 3])
async def test_no_third_connection(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    application_url: str, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
    unused_tcp_port_factory: Callable[[], int], paths: int,
) -> None:
    proxies = [f"http://127.0.0.1:{unused_tcp_port_factory()}" for _ in range(paths)]
    access, secret = await setup_proxy(frontend_client, auth_headers, frontend_di, control, "managed", proxies)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    async with AsyncClient(base_url=application_url, trust_env=False) as client:
        response = await client.post("chat/completions", headers={"authorization": f"Bearer {secret}"}, json={
            "model": "test/chat", "messages": [{"role": "user", "content": "ok"}],
        })
    assert response.status_code == 503 and "egress_unavailable" in response.text
    assert "127.0.0.1" not in response.text and secret not in response.text
    row = await RouterOperation.get(response.headers["x-request-id"])
    assert row and row.state == "rejected" and row.receipt and row.network_path
    assert row.held_rub == 0 and row.usage_id is None and row.receipt["proxy_connect_failed"] is True
    assert row.receipt.get("proxy_attempt") == ("replacement" if paths > 1 else None)
    assert bool(row.network_path.get("failed_proxy")) == (paths > 1)
    assert "127.0.0.1" not in str(row.network_path)


@pytest.mark.parametrize("fault", ["lost", "withdraw", "cancel"])
async def test_reconnect_control_fault(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    router_executable: Path, frontend_app: FastAPI, emulator_server: EmulatorServer,
    control: RouterControl, monkeypatch: pytest.MonkeyPatch,
    refused_proxy: str, unused_tcp_port_factory: Callable[[], int], fault: str,
) -> None:
    proxies = [refused_proxy, f"http://127.0.0.1:{unused_tcp_port_factory()}"]
    access, secret = await setup_proxy(frontend_client, auth_headers, frontend_di, control, "managed", proxies)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    actions: list[str] = []
    committed: list[str] = []
    finalized = asyncio.Event()

    async def disrupted(scope: Scope, receive: Receive, send: Send) -> None:
        action = URL(scope=scope).path.rsplit("/", 1)[-1]
        actions.append(action)
        if action == "reconnect":
            if fault == "withdraw":
                access.proxy.proxies = [refused_proxy]
            else:
                async def discard(message: Message) -> None:
                    if message["type"] == "http.response.start":
                        assert message["status"] == 200
                    elif message["type"] == "http.response.body" and message.get("body"):
                        assert isinstance(message["body"], bytes)
                        committed.append(str(parse_json_object(message["body"])["operation_id"]))

                await frontend_app(scope, receive, discard)
                if fault == "cancel":
                    async with asyncio.timeout(4):
                        _ = await finalized.wait()
                    return
                await Response("Lost grant", status_code=502)(scope, receive, send)
                return
        await frontend_app(scope, receive, send)
        if action == "finish":
            finalized.set()

    with emulator_server.serve(disrupted, strip_prefix=True) as origin:
        async with (
            running_router(router_executable, origin + CONTROL, identity=router_identity_env()) as (url, _),
            AsyncClient(base_url=url, trust_env=False, timeout=20) as client,
        ):
            request = asyncio.create_task(client.post("chat/completions", headers={"authorization": f"Bearer {secret}"}, json={
                "model": "test/chat", "messages": [{"role": "user", "content": "ok"}],
            }))
            if fault == "cancel":
                # Close the client socket after the grant commits, before Router sees it.
                async with asyncio.timeout(3):
                    while not committed:
                        await asyncio.sleep(0.01)
                    assert request.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        _ = await request
                    _ = await finalized.wait()
                operation_id, = committed
            else:
                response = await request
                assert response.status_code == 503
                operation_id = response.headers["x-request-id"]
                if fault == "lost":
                    assert "control_unavailable" in response.text and "Lost grant" not in response.text
                else:
                    assert "egress_unavailable" in response.text
                metrics = router_metrics((await client.get(url.removesuffix("/v1") + "/metrics")).text)
                for stage in ("admission", "reconnect", "confirmation"):
                    assert metrics[f"router_{stage}_seconds_count"] == "1"
    assert actions == ["admit", "reconnect", "finish"]
    row = await RouterOperation.get(operation_id)
    assert row and row.network_path and row.usage_id is None and row.charged_rub is None
    assert row.state == "rejected" and row.held_rub == 0
    assert row.receipt and row.receipt["proxy_attempt"] == "not_sent"
    assert bool(row.network_path.get("failed_proxy")) == (fault != "withdraw")


@pytest.mark.parametrize("mode", ["byok", "managed"])
async def test_prefix_cache_survives_proxy_reranking(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    application_url: str, control: RouterControl, monkeypatch: pytest.MonkeyPatch, mode: str,
) -> None:
    peers = [ProxyPeer(usage={
        "prompt_tokens": 100, "completion_tokens": 4, "total_tokens": 104,
        "prompt_tokens_details": {"cached_tokens": read, "cache_write_tokens": 80 - read},
    }) for read in (0, 80)]
    async with (
        await asyncio.start_server(peers[0].serve, "127.0.0.1", 0) as first,
        await asyncio.start_server(peers[1].serve, "127.0.0.1", 0) as second,
        AsyncClient(base_url=application_url, trust_env=False, timeout=20) as client,
    ):
        proxies = [f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}" for server in (first, second)]
        access, secret = await setup_proxy(
            frontend_client, auth_headers, frontend_di, control, mode, proxies, daily_limit="3",
        )
        monkeypatch.setattr(frontend_di.router_http, "access", access)
        target = access.deployment.routes[0]
        if mode == "managed":
            await BillingResourcePrice.replace_catalog(target.company_id, {
                "llm": {"*": 0.001, "cache_read": 0.0001, "cache_write": 0.002},
            })
        paths = [(await control.egress.plan(target.endpoint, "proxy", [url])).path for url in proxies]
        for path, micros in zip(paths, (1_000, 50_000), strict=True):
            await control.egress.observe(path, micros, failed=False)
        prefix = {"role": "system", "content": "shared prefix"}
        headers = {"authorization": f"Bearer {secret}"}
        payload: JsonObject = {"model": "test/chat", "prompt_cache_key": "session", "session_id": "public-group"}
        operations: list[RouterOperation] = []
        keys: list[tuple[str, str]] = []
        for invalid in ({"cache_scope": "untrusted"}, {"session_id": ""}, {"prompt_cache_key": 1}):
            bad = await client.post("chat/completions", headers=headers, json={
                "model": "test/chat", "messages": [prefix], **invalid,
            })
            assert bad.status_code == 400
            assert await RouterOperation.get(bad.headers["x-request-id"]) is None
        for index, peer in enumerate(peers):
            if index:
                await control.egress.observe(paths[0], 1_000_000, failed=False)
            payload["messages"] = [prefix, {"role": "user", "content": str(index)}]
            response = await client.post("chat/completions", headers=headers, json=payload)
            assert response.status_code == 200, response.text
            request_headers, body = peer.requests[0]
            assert secret.encode() not in request_headers
            assert (b"Bearer client-key" if mode == "byok" else b"Bearer provider-key") in request_headers
            upstream = parse_json_object(body)
            assert upstream["messages"] == payload["messages"] and upstream["model"] == "upstream"
            hint = upstream["prompt_cache_key"]
            assert isinstance(hint, str) and len(hint) == 64 and "session" not in hint
            session = upstream["session_id"]
            assert isinstance(session, str) and len(session) == 64 and session != hint
            keys.append((hint, session))
            assert parse_json_object(response.content)["usage"] == peer.usage
            row = await RouterOperation.get(response.headers["x-request-id"])
            assert row and row.receipt and row.state == "settled" and row.held_rub == 0
            counters = require_json_object(row.receipt["usage"])
            assert counters["total_tokens"] == 104
            assert counters["prompt_tokens_details"] == peer.usage["prompt_tokens_details"]
            price = Decimal("0.032" if index else "0.184")
            assert row.charged_rub == (price if mode == "managed" else 0)
            operations.append(row)
        assert len(set(keys)) == 1
        left, right = operations
        assert left.connection_revision == right.connection_revision and left.cost_origin == right.cost_origin
        assert left.network_path != right.network_path and left.usage_id != right.usage_id
        if mode == "managed":
            assert access.llm.openai is not None
            access.llm.openai.api_key = "rotated"
        else:
            changed = await frontend_client.patch(f"{CUSTOM}/lab", headers=auth_headers, json={"api_key": "rotated"})
            assert changed.status_code == 200
        access.proxy.proxies = [proxies[0]]
        rotated = await client.post("chat/completions", headers=headers, json=payload)
        assert rotated.status_code == 200, rotated.text
        rotated_row = await RouterOperation.get(rotated.headers["x-request-id"])
        assert rotated_row and rotated_row.connection_revision != left.connection_revision
        assert rotated_row.charged_rub == left.charged_rub
        wire, content = peers[0].requests[1]
        assert b"Bearer rotated" in wire
        rotated_request = parse_json_object(content)
        assert rotated_request["prompt_cache_key"] != keys[0][0]
        assert rotated_request["session_id"] != keys[0][1]
        access.proxy.proxies = []
        denied = await client.post("chat/completions", headers=headers, json=payload)
        assert denied.status_code == 403 and [len(peer.requests) for peer in peers] == [2, 1]
