"""Секции настроек приходят в конструктор, пустое обязательное поле роняет вызов."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from apps.sandbox.capability.services.sandbox_codegen import codegen_provider
from apps.flows.src.runtime.nodes import (
    code_agent_capability_url,
    code_agent_flows_llm_url,
)
from apps.realtime.services.bus_service import RealtimeBusService
from apps.realtime.services.command_dispatcher import CommandDispatcher
from core.clients.pravo import PravoClient, pravo_request_headers
from core.config.models import (
    AuthConfig,
    LLMConfig,
    PlatformBrandConfig,
    PushConfig,
    RealtimeConfig,
    ServerConfig,
)
from core.platform_brand.resolver import BrandResolver, require_primary_brand


def _brand(name: str) -> PlatformBrandConfig:
    return PlatformBrandConfig(
        platform_name=name,
        support_email="a@acme.test",
        models_product_name="Models",
        voice_product_name="Voice",
        llms_display_label="LLMs",
        flows_product_label="Flows",
    )


def _resolver(
    *,
    domain: str,
    brands: dict[str, PlatformBrandConfig],
) -> BrandResolver:
    return BrandResolver(
        platform_brands=brands,
        primary_platform_domain=domain,
        auth=AuthConfig(),
        push=PushConfig(),
        server=ServerConfig(),
    )


def test_codegen_provider_reads_llm_section() -> None:
    assert codegen_provider(None, LLMConfig(provider="openrouter")) == "openrouter"
    assert codegen_provider("  ", LLMConfig(provider="google")) == "google"
    assert codegen_provider("anthropic", LLMConfig(provider="google")) == "anthropic"


def test_codegen_provider_blank_section_raises() -> None:
    with pytest.raises(
        ValueError,
        match="sandbox.codegen: llm.provider is required for an explicit model",
    ):
        _ = codegen_provider(None, LLMConfig(provider=""))
    with pytest.raises(
        ValueError,
        match="sandbox.codegen: llm.provider is required for an explicit model",
    ):
        _ = codegen_provider("   ", LLMConfig(provider="   "))


def test_code_agent_urls_come_from_server_section() -> None:
    server = ServerConfig(
        flows_service_url="http://flows.test",
        sandbox_service_url="http://sandbox.test",
    )
    assert code_agent_flows_llm_url(server) == "http://flows.test/flows/api/v1/llm/v1"
    assert code_agent_capability_url(server) == "http://sandbox.test"


def test_bus_keeps_command_deadline_from_realtime_section() -> None:
    cfg = RealtimeConfig(command_deadline_seconds=12)
    bus = RealtimeBusService(cfg, CommandDispatcher(cfg))
    assert bus.command_deadline_seconds == 12


def test_bus_rejects_non_positive_deadline() -> None:
    with pytest.raises(ValidationError):
        _ = RealtimeConfig(command_deadline_seconds=0)
    broken = RealtimeConfig.model_construct(command_deadline_seconds=0)
    with pytest.raises(
        ValueError,
        match="realtime.command_deadline_seconds must be greater than 0.",
    ):
        _ = RealtimeBusService(broken, CommandDispatcher(broken))


def test_pravo_user_agent_uses_primary_brand() -> None:
    resolver = _resolver(domain="acme.test", brands={"acme.test": _brand("Acme")})
    headers = pravo_request_headers(resolver)
    assert headers["User-Agent"] == (
        "Mozilla/5.0 (compatible; AcmePravoClient/1.0; +https://acme.test); lang=ru"
    )


def test_pravo_missing_primary_brand_raises() -> None:
    resolver = _resolver(domain="missing.test", brands={})
    missing = "platform_brands missing primary domain 'missing.test'"
    with pytest.raises(ValueError, match=missing):
        _ = require_primary_brand(resolver)
    with pytest.raises(ValueError, match=missing):
        _ = PravoClient(resolver)


def test_primary_brand_blank_name_raises() -> None:
    resolver = _resolver(domain="acme.test", brands={"acme.test": _brand("  ")})
    with pytest.raises(ValueError, match="platform brand name is required"):
        _ = require_primary_brand(resolver)


def test_primary_brand_blank_domain_raises() -> None:
    resolver = _resolver(domain="  ", brands={})
    with pytest.raises(ValueError, match="primary_platform_domain is required"):
        _ = require_primary_brand(resolver)
