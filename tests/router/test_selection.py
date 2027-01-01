"""Cross-project selection must agree with the catalog on every Rust replica."""

from asyncio import gather
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient
from openai import APIStatusError, PermissionDeniedError
from pydantic import SecretStr, ValidationError

from apps.frontend.di import FrontendDi
from core.ai.models.model_record import AIModelRecord
from core.ai.providers import AICapability
from core.ai.router_control import RouterControl
from core.ai.router_routes import RouterDeployment, RouterTarget
from core.models.billing_resource_price import BillingResourcePrice
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.financial import post_test_movement
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN, router_identity_env
from tests.router.application import (
    CONTROL,
    KEYS,
    application_access,
    attach_chat_provider,
    policy,
    seed_application_key,
)
from tests.router.client import Router, running_router, sdk
from tests.router.native import claude_payload
from tests.router.provider_events import install_messages_provider


def test_matching_alias_and_version_do_not_establish_equivalence() -> None:
    first = RouterTarget(
        company_id="tenant", project_id="support", user_id="issuer", model_id="vendor/model-v1",
        methods=["chat/completions"], revision="v1", provider="custom:first", provider_model="model-v1",
        endpoint="https://first.example.test/v1", egress="direct",
    )
    second = RouterTarget.model_validate({
        **first.model_dump(), "provider": "custom:second", "endpoint": "https://second.example.test/v1",
    })
    for routes in ([first, second], [second, first]):
        with pytest.raises(ValidationError, match="Ambiguous Router route"):
            _ = RouterDeployment(service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", routes=routes)


@pytest.mark.usefixtures("openai_chat_deployment")
async def test_new_project_methods_do_not_expand_grants(
    frontend_di: FrontendDi, auth_headers: dict[str, str], application_url: str,
    monkeypatch: pytest.MonkeyPatch, router_control_url: Router, control: RouterControl,
) -> None:
    origin, sends, _ = router_control_url
    grant = {**policy("managed"), "grants": {"a": ["chat/completions"], "b": ["responses"]}}
    owner, secret = await seed_application_key(auth_headers, grant)
    primary = RouterTarget(
        company_id=owner.company_id, project_id="support", user_id=owner.created_by, model_id="a",
        methods=["chat/completions"], revision="v1", provider="openai", provider_model="upstream",
        endpoint=origin + "/v1", egress="direct", maximum_token_rub=Decimal(1),
    )
    access = application_access(primary, frontend_di, control)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    async with sdk(application_url, secret) as client:
        assert [model.id for model in (await client.models.list()).data] == ["a"]
        access.deployment.routes = [
            RouterTarget.model_validate({
                **primary.model_dump(), "model_id": model, "methods": ["chat/completions", "responses"],
            })
            for model in ("a", "b")
        ]
        allowed = {model.id: model.to_dict()["allowed_methods"] for model in (await client.models.list()).data}
        assert allowed == grant["grants"]
        for model, extras in (("b", {}), ("a", {"fallback_models": ["b"]})):
            with pytest.raises(PermissionDeniedError):
                _ = await client.chat.completions.create(
                    model=model, messages=[{"role": "user", "content": "hello"}], extra_body=extras,
                )
        assert not sends


@pytest.mark.usefixtures("openai_chat_deployment")
async def test_same_alias_checks_the_whole_selection_before_first_send(
    frontend_client: AsyncClient, frontend_di: FrontendDi, frontend_app: FastAPI, monkeypatch: pytest.MonkeyPatch,
    auth_headers: dict[str, str], auth_headers_company2: dict[str, str], application_url: str,
    router_executable: Path, router_control_url: Router, emulator_server: EmulatorServer, control: RouterControl,
) -> None:
    origin, sends, _ = router_control_url
    models = ["test/chat", "test/backup"]
    grant = {**policy("managed"), "grants": {name: ["chat/completions"] for name in models}}
    owner, secret = await seed_application_key(auth_headers, grant)
    _ = await post_test_movement(owner.company_id, 10)
    await BillingResourcePrice.replace_catalog(owner.company_id, {"llm": {"*": 0.001}})
    blocked = AIModelRecord(
        provider="openai", model_id=uuid4().hex, capabilities=(AICapability.LLM_CHAT,),
        payload={"endpoints": ["chat/completions"]},
    )
    primary = RouterTarget(
        company_id=owner.company_id, project_id="support", user_id=owner.created_by,
        model_id=models[0], methods=["chat/completions"], revision="v1",
        provider="openai", provider_model="upstream", endpoint=origin + "/v1", egress="direct",
        maximum_token_rub=Decimal(1),
    )
    backup = primary.model_copy(update={"model_id": models[1], "provider_model": blocked.model_id})
    access = application_access(primary, frontend_di, control)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    other, second_key = await seed_application_key(auth_headers_company2, grant)
    try:
        assert other.company_id != owner.company_id
        foreign = {"company_id": other.company_id, "user_id": other.created_by}
        # Invert both the publication order and the blocked alias in the second company.
        routes = [
            primary.model_copy(update={"model_id": models[1], "project_id": "private"}),
            primary.model_copy(update={**foreign, "model_id": models[1]}),
            backup.model_copy(update={**foreign, "model_id": models[0]}),
            primary, backup,
        ]
        access.deployment.routes = routes
        _ = await AIModelRecord.set(blocked)
        async with sdk(application_url, secret) as initial:
            assert {m.id for m in (await initial.models.list()).data} == set(models)
        blocked.availability_status = "disabled"
        _ = await AIModelRecord.set(blocked)
        with emulator_server.serve(frontend_app, strip_prefix=True) as server:
            async with running_router(router_executable, server + CONTROL, identity=router_identity_env()) as (replica, _proc):
                for url in (application_url, replica):
                    async with sdk(url, secret) as first, sdk(url, second_key) as second:
                        assert [m.id for m in (await first.models.list()).data] == [models[0]]
                        assert [m.id for m in (await second.models.list()).data] == [models[1]]
                        for client in (first, second):
                            with pytest.raises(PermissionDeniedError):
                                _ = await client.chat.completions.create(
                                    model=models[0], messages=[{"role": "user", "content": "hello"}],
                                    extra_body={"fallback_models": models[1:]},
                                )
                    assert not sends
                    access.deployment.routes = list(reversed(routes))
        async with sdk(application_url, secret) as client:
            answer = await client.chat.completions.create(
                model=models[0], messages=[{"role": "user", "content": "hello"}],
            )
            assert answer.model == models[0] and sends == ["Bearer provider-key"]
    finally:
        _ = await AIModelRecord.delete_by_id(blocked.ai_model_id)
        removed = await frontend_client.delete(f"{KEYS}/{other.key_id}", headers=auth_headers_company2)
        assert removed.status_code == 200


async def test_project_quota_and_protocol_are_bound_before_delivery(
    frontend_client: AsyncClient, frontend_di: FrontendDi, frontend_app: FastAPI, monkeypatch: pytest.MonkeyPatch,
    auth_headers: dict[str, str], application_url: str, router_executable: Path,
    router_control_url: Router, emulator_server: EmulatorServer, control: RouterControl,
) -> None:
    chat_origin, chat_sends, _ = router_control_url
    messages_provider = FastAPI()
    native_sends: list[str] = []
    install_messages_provider(messages_provider, native_sends)
    shared = {**policy("byok"), "grants": {"test/opus": ["chat/completions"]}}
    private = {**shared, "project_id": "private", "grants": {"test/opus": ["messages"]}}
    owner, first = await seed_application_key(auth_headers, shared)
    _, rotated = await seed_application_key(auth_headers, shared)
    _, separate = await seed_application_key(auth_headers, private)
    with (
        emulator_server.serve(messages_provider) as messages_origin,
        emulator_server.serve(frontend_app, strip_prefix=True) as server,
    ):
        chat = RouterTarget(
            company_id=owner.company_id, user_id=owner.created_by, project_id="support", model_id="test/opus",
            methods=["chat/completions"], revision="chat-v1", provider="custom:lab", provider_model="upstream",
            endpoint=chat_origin + "/v1", egress="direct",
        )
        native = RouterTarget.model_validate({
            **chat.model_dump(), "project_id": "private", "methods": ["messages"], "revision": "messages-v1",
            "provider": "custom:messages", "custom_adapter": "anthropic", "endpoint": messages_origin + "/v1",
        })
        await attach_chat_provider(frontend_client, auth_headers, chat)
        await attach_chat_provider(frontend_client, auth_headers, native, key="messages-key")
        access = application_access(chat, frontend_di, control)
        access.deployment.routes = [native, chat]
        monkeypatch.setattr(frontend_di.router_http, "access", access)
        for project in ("support", "private"):
            updated = await frontend_client.put(f"{KEYS}/project-limits", headers=auth_headers, json={
                "project_id": project, "revision": 0, "byok_daily_requests": 2, "managed_daily_limit_rub": None,
            })
            assert updated.status_code == 200

        async def ask(url: str, secret: str, prompt: str = "hello") -> int:
            async with sdk(url, secret) as client:
                try:
                    answer = await client.chat.completions.create(
                        model="test/opus", messages=[{"role": "user", "content": prompt}],
                    )
                except APIStatusError as error:
                    if error.status_code == 429:
                        assert error.code == "project_byok_quota_exceeded"
                    if error.status_code == 502:
                        assert error.code == "upstream_timeout"
                    return error.status_code
                assert answer.model == "test/opus"
                return 200

        async def messages(url: str, secret: str, scenario: str = "normal") -> int:
            async with AsyncClient(base_url=url, trust_env=False) as client:
                reply = await client.post("messages", json=claude_payload(scenario, stream=False), headers={
                    "x-api-key": secret, "anthropic-version": "2023-06-01",
                })
                return reply.status_code

        async with running_router(router_executable, server + CONTROL, identity=router_identity_env()) as (replica, _proc):
            assert await ask(application_url, separate) == await messages(replica, first) == 403
            assert not chat_sends and not native_sends
            # The same alias cannot act as an implicit fallback across protocols or projects.
            assert await ask(replica, first, "timeout") == 502
            assert chat_sends == ["Bearer client-key"] and not native_sends
            assert await messages(application_url, separate, "overloaded") == 503
            assert chat_sends == ["Bearer client-key"] and native_sends == ["messages-key"]
            # Both failed POSTs consumed one admission each. Race for the last slot after recovery.
            results = await gather(ask(application_url, first), ask(replica, rotated))
            assert sorted(results) == [200, 429]
            assert await messages(replica, separate) == 200
            assert await messages(application_url, separate) == 429
            assert chat_sends == ["Bearer client-key"] * 2 and native_sends == ["messages-key"] * 2
