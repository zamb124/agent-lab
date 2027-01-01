"""Real Router connections to loopback only. HTTP refusals are terminal for network selection."""

import asyncio
from base64 import b64encode
from pathlib import Path

import pytest
from fastapi import FastAPI, Response
from pydantic import SecretStr

from core.ai.adapters import create_model_catalog_adapter_registry
from core.ai.inference import invoke
from core.ai.llm_models_service import can_probe_on_sync
from core.ai.providers import LLM_PROVIDER_DEFAULT_BASE_URLS, LLM_PROVIDER_DEFAULT_MODELS_URLS
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_network import available_route, network_policy, scoped_proxy
from core.ai.router_routes import RouterDeployment
from core.authz import AuthzService
from core.config import ProxyConfig, get_settings
from core.config.loader import get_project_root, load_json_config
from core.config.models import LLMConfig, OpenRouterProviderConfig
from core.config.router_egress import RouterEgressPolicy
from core.models.identity_models import SYSTEM_COMPANY_ID, Company
from core.types import parse_yaml_value, require_json_object
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.router_gateway import serve_router_control
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN


async def test_system_and_company_routes_only_narrow_permissions(monkeypatch: pytest.MonkeyPatch) -> None:
    deployment = RouterEgressPolicy(
        providers={"aitunnel": "direct", "openai": "proxy", "custom:lab": "direct_then_proxy", "yandex": "blocked"},
        flexible_providers=["aitunnel", "yandex"], proxy_origins=["https://restricted.test:443"],
    )
    rules = {
        SYSTEM_COMPANY_ID: {"aitunnel": "proxy", "custom:lab": "blocked"},
        "team": {"aitunnel": "direct", "openai": "proxy_then_direct", "custom:lab": "proxy_then_direct"},
    }

    async def overrides(company_id: str) -> dict[str, dict[str, str]]:
        assert company_id in rules
        return rules

    monkeypatch.setattr(Company, "router_overrides", staticmethod(overrides))
    assert await network_policy(deployment, SYSTEM_COMPANY_ID, inherited=True) is deployment
    inherited = await network_policy(deployment, "team", inherited=True)
    assert inherited.choices("aitunnel") == ("proxy", "blocked")
    assert inherited.choices("yandex") == ("blocked",)
    assert inherited.mode_for("custom:lab") == "direct_then_proxy"
    effective = await network_policy(deployment, "team")
    assert effective.mode_for("aitunnel") == effective.mode_for("openai") == "blocked"
    assert effective.mode_for("custom:lab") == "proxy_then_direct"
    assert effective.egress_for("custom:lab", "https://restricted.test/v1") == "proxy"
    assert effective.egress_for("custom:lab", "https://other.test/v1", "proxy") == "proxy"
    assert deployment.mode_for("aitunnel") == "direct"


async def test_catalog_uses_only_permitted_paths(
    router_executable: Path, emulator_server: EmulatorServer, control: RouterControl,
    authz_service: AuthzService, monkeypatch: pytest.MonkeyPatch, unused_tcp_port: int,
) -> None:
    deployment = RouterDeployment(
        service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="metadata",
    )
    control.egress.policy.providers["openrouter"] = "direct_then_proxy"
    access = RouterApplicationAccess(authz_service, control, deployment, LLMConfig(), ProxyConfig())
    calls: list[str] = []
    supplier = FastAPI()
    body = b'{"data":[{"id":"test"}]}'

    @supplier.get("/models")
    async def catalog() -> Response:
        calls.append("direct")
        return Response(body, status_code=status, media_type="application/json")

    async def proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            _ = await reader.readuntil(b"\r\n\r\n")
            calls.append("proxy")
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
                         + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async def discover() -> int:
        reply = await invoke("models", {"model": "catalog"}, provider="openrouter", purpose="discovery", timeout=10)
        return reply.status_code

    async with serve_router_control(router_executable, emulator_server, access) as url, (
        await asyncio.start_server(proxy, "127.0.0.1", 0)
    ) as server:
        monkeypatch.setattr(get_settings().server, "router_service_url", url.removesuffix("/v1"))
        access.proxy = ProxyConfig(enabled=True, proxies=[f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"])
        with emulator_server.serve(supplier) as origin:
            access.llm.openrouter = OpenRouterProviderConfig(
                api_key="fixture", base_url=origin, models_url=origin + "/models",
            )
            for status in (401, 403, 429, 451, 200):
                calls.clear()
                assert await discover() == status
                assert calls == ["direct"]
            calls.clear()
            control.egress.policy.providers["openrouter"] = "proxy_then_direct"
            active = access.proxy.proxies
            access.proxy.proxies = [f"http://127.0.0.1:{unused_tcp_port}"]
            status = 200
            assert await discover() == 200
            assert calls == ["direct"]
            calls.clear()
            access.proxy.proxies = active
            assert await discover() == 200
            assert calls == ["proxy"]
            calls.clear()
            control.egress.policy.providers["openrouter"] = "blocked"
            assert await discover() == 403
            assert not calls
            control.egress.policy.providers["openrouter"] = "proxy"
            assert await discover() == 200
            assert calls == ["proxy"]
            calls.clear()
            access.proxy.proxies.insert(0, f"http://127.0.0.1:{unused_tcp_port}")
            assert await discover() == 200
            assert calls == ["proxy"]
            calls.clear()
            _ = access.proxy.proxies.pop(0)
            access.proxy.enabled = False
            assert await discover() == 503
            assert not calls
            access.proxy.enabled = True
            control.egress.policy.providers["openrouter"] = "direct_then_proxy"
            access.llm.openrouter.models_url = f"http://127.0.0.1:{unused_tcp_port}/models"
            assert await discover() == 200
            assert calls == ["proxy"]
            # Direct is down. Neither a dead first tunnel nor a warm pool
            # may cause a duplicate GET to the catalog.
            access.proxy.proxies.insert(0, f"http://127.0.0.1:{unused_tcp_port}")
            for _ in range(2):
                calls.clear()
                assert await discover() == 200
                assert calls == ["proxy"]


def test_deployment_covers_every_builtin_and_protects_catalog_origins() -> None:
    config = load_json_config(get_project_root() / "conf.json", silent=True)
    proxy = require_json_object(config["proxy"], "proxy")
    policy = RouterEgressPolicy.model_validate(proxy["router"])
    assert not policy.allow_http_connect
    assert not policy.http_connect_catalogs
    assert policy.providers.keys() == LLM_PROVIDER_DEFAULT_BASE_URLS.keys()
    assert policy.providers.keys() == LLM_PROVIDER_DEFAULT_MODELS_URLS.keys()
    russian = {"bothub", "caila", "cloud_ru", "aitunnel", "yandex"}
    assert set(policy.flexible_providers) == russian
    assert {name for name, mode in policy.providers.items() if mode == "direct"} == russian
    for name in policy.providers.keys() - russian:
        assert policy.providers[name] == "proxy"
        assert policy.choices(name) == ("proxy", "blocked")
    policy.providers["custom:approved"] = "direct"
    for name, mode in policy.providers.items():
        if name.startswith("custom:"):
            continue
        for url in (LLM_PROVIDER_DEFAULT_BASE_URLS[name], LLM_PROVIDER_DEFAULT_MODELS_URLS[name]):
            assert policy.egress_for(name, url) == mode
            assert policy.egress_for("custom:approved", url) == "blocked"
    assert policy.egress_for("custom:approved", "https://huggingface.co/api/models") == "blocked"
    assert policy.egress_for("custom:undeclared", "https://new.test") == "blocked"


async def test_production_connect_only_for_approved_builtin_https_origins(control: RouterControl) -> None:
    root = get_project_root()
    config = load_json_config(root / "conf.json", silent=True)
    proxy = require_json_object(config["proxy"])
    prod = require_json_object(parse_yaml_value((root / "deploy/helm/agent-lab/values-prod.yaml").read_text()))
    router = require_json_object(prod["router"])
    policy = RouterEgressPolicy.model_validate({
        **require_json_object(proxy["router"]), "http_connect_providers": router["httpConnectProviders"],
    })
    allowed = {name for name, mode in policy.providers.items() if mode == "proxy"}
    assert len(allowed) == 12 and set(policy.http_connect_providers) == allowed
    pool = ["http://user:password@proxy.test:3128"]
    config_proxy = ProxyConfig(enabled=True, proxies=pool, router=policy)
    control.egress.policy = policy
    assert not policy.allow_http_connect and not policy.permits_http_connect()
    for provider, base in LLM_PROVIDER_DEFAULT_BASE_URLS.items():
        endpoint = base + "/chat/completions"
        catalog = LLM_PROVIDER_DEFAULT_MODELS_URLS[provider]
        if provider not in allowed:
            assert not control.egress.candidates(endpoint, pool)
            continue
        assert available_route(config_proxy, provider, catalog, catalog=True) == "proxy"
        assert available_route(config_proxy, provider, endpoint) == "proxy"
        plan = await control.egress.plan(endpoint, "proxy", pool)
        path, grant = plan.path, plan.egress
        assert path.proxy and not path.alternate_direct and grant["connect_only"] is True
        assert not policy.scoped({provider: "blocked"}).permits_http_connect(endpoint=endpoint)
        assert not control.egress.candidates(endpoint.replace("https:", "http:"), pool)
    for url in ("https://custom.test", "https://api.openai.com.invalid/v1", "https://api.openai.com:8443/v1"):
        assert not control.egress.candidates(url, pool)
    for invalid in (["groq", "groq"], ["yandex"], ["custom:lab"], ["missing"]):
        with pytest.raises(ValueError, match="HTTP CONNECT providers"):
            _ = RouterEgressPolicy(providers=policy.providers, http_connect_providers=invalid)


def test_http_connect_exception_is_limited_to_selected_proxy_catalogs() -> None:
    policy = RouterEgressPolicy(
        providers={"groq": "proxy", "mistral": "proxy"}, http_connect_catalogs=["groq"],
    )
    proxy = ProxyConfig(enabled=True, proxies=["http://proxy.test:8080"], router=policy)
    endpoint = LLM_PROVIDER_DEFAULT_MODELS_URLS["groq"]
    assert available_route(proxy, "groq", endpoint, catalog=True) == "proxy"
    assert available_route(proxy, "groq", endpoint) == "no_proxy"
    assert available_route(proxy, "groq", "http://provider.test/models", catalog=True) == "no_proxy"
    assert available_route(proxy, "mistral", LLM_PROVIDER_DEFAULT_MODELS_URLS["mistral"], catalog=True) == "no_proxy"
    assert not policy.scoped({"groq": "blocked"}).permits_http_connect("groq")
    for invalid in (["groq", "groq"], ["mistral"], ["unknown"]):
        with pytest.raises(ValueError, match="HTTP CONNECT catalogs"):
            _ = RouterEgressPolicy(providers={"groq": "proxy", "mistral": "direct"}, http_connect_catalogs=invalid)


@pytest.mark.parametrize("provider", ["deepinfra", "huggingface"])
def test_catalog_transport_does_not_enable_embedding_probes(provider: str) -> None:
    settings = get_settings()
    adapter = create_model_catalog_adapter_registry(settings).get(provider)
    policy = RouterEgressPolicy(providers={provider: "proxy"}, http_connect_catalogs=[provider])
    proxy = ProxyConfig(enabled=True, proxies=["http://proxy.test:8080"], router=policy)
    endpoint = LLM_PROVIDER_DEFAULT_MODELS_URLS[provider]
    assert available_route(proxy, provider, endpoint, catalog=True) == "proxy"
    assert not can_probe_on_sync(adapter, settings.llm, proxy)
    proxy.proxies = ["https://proxy.test:8443"]
    assert can_probe_on_sync(adapter, settings.llm, proxy)
    proxy.router = policy.scoped({provider: "blocked"})
    assert not can_probe_on_sync(adapter, settings.llm, proxy)


async def test_common_pool_auth_is_confined_to_https_tunnels(
    router_executable: Path, emulator_server: EmulatorServer, control: RouterControl,
    authz_service: AuthzService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    endpoint = "https://provider.test/models"
    pool = ["http://user:p%40ss@proxy.test:3128", "http://user:other@PROXY.test:3128/"]
    assert not control.egress.candidates(endpoint, pool)
    assert not control.egress.candidates(endpoint, ["https://user:bad%0Avalue@proxy.test"])
    control.egress.policy.allow_http_connect = True
    assert not control.egress.candidates("http://127.0.0.1:8000", pool)
    assert not control.egress.candidates(endpoint, ["socks5://proxy.test", "http://proxy.test/other"])
    plan = await control.egress.plan(endpoint, "proxy", pool)
    path, grant = plan.path, plan.egress
    assert not path.can_replace
    assert grant == {"kind": "proxy", "url": "http://proxy.test:3128", "connect_only": True,
                     "auth": {"username": "user", "password": "p@ss"}}
    assert all(v not in path.model_dump_json() for v in ("user", "p@ss", "proxy.test"))
    observed: list[bytes] = []

    async def proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            observed.append(await reader.readuntil(b"\r\n\r\n"))
            writer.write(b"HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    deployment = RouterDeployment(
        service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="metadata",
    )
    llm = LLMConfig(openrouter=OpenRouterProviderConfig(api_key="provider-fixture", models_url=endpoint))
    control.egress.policy = RouterEgressPolicy(providers={"openrouter": "proxy"}, http_connect_catalogs=["openrouter"])
    assert not control.egress.candidates(endpoint, pool)
    assert not control.egress.candidates("http://127.0.0.1:8000", pool, catalog_provider="openrouter")
    access = RouterApplicationAccess(authz_service, control, deployment, llm, ProxyConfig(enabled=True))
    async with serve_router_control(router_executable, emulator_server, access) as url, (
        await asyncio.start_server(proxy, "127.0.0.1", 0)
    ) as server:
        monkeypatch.setattr(get_settings().server, "router_service_url", url.removesuffix("/v1"))
        for password in ("first", "second"):
            observed.clear()
            access.proxy.proxies = [f"http://user:{password}@127.0.0.1:{server.sockets[0].getsockname()[1]}"]
            reply = await invoke("models", {"model": "catalog"}, provider="openrouter", purpose="discovery", timeout=10)
            assert reply.status_code >= 400
            assert observed
            for connect in observed:
                assert connect.startswith(b"CONNECT provider.test:443 ")
                assert b"proxy-authorization: basic " + b64encode(f"user:{password}".encode()).lower() in connect.lower()
                assert b"provider-fixture" not in connect
            assert password not in reply.text


async def test_background_routes_use_inherited_policy_and_first_permitted_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def overrides(company_id: str) -> dict[str, dict[str, str]]:
        return {SYSTEM_COMPANY_ID: {"openrouter": "proxy"}, company_id: {"openai": "blocked"}}

    monkeypatch.setattr(Company, "router_overrides", staticmethod(overrides))
    proxy = ProxyConfig(
        enabled=True, proxies=["http://proxy.test:8080"],
        router=RouterEgressPolicy(providers={
            "openrouter": "direct_then_proxy", "deepinfra": "proxy_then_direct",
            "openai": "direct", "bothub": "direct_then_proxy",
        }),
    )
    scoped = await scoped_proxy(proxy, "team")
    assert available_route(scoped, "openrouter", LLM_PROVIDER_DEFAULT_MODELS_URLS["openrouter"]) == "no_proxy"
    assert available_route(scoped, "deepinfra", LLM_PROVIDER_DEFAULT_MODELS_URLS["deepinfra"]) == "no_proxy"
    assert available_route(scoped, "openai", LLM_PROVIDER_DEFAULT_MODELS_URLS["openai"]) == "blocked"
    assert available_route(scoped, "bothub", LLM_PROVIDER_DEFAULT_MODELS_URLS["bothub"]) == "direct"
    assert proxy.router.mode_for("openai") == "direct"
    scoped.proxies = ["https://proxy.test:8443"]
    assert available_route(scoped, "openrouter", LLM_PROVIDER_DEFAULT_MODELS_URLS["openrouter"]) == "proxy"
