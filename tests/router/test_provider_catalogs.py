"""System discovery through the compiled gateway, without an upstream account."""

from fastapi import FastAPI, HTTPException, Request

from core.ai.adapters import create_model_catalog_adapter_registry
from core.config import BaseSettings
from core.types import JsonObject
from tests.fixtures.emulators import EmulatorServer


async def test_public_discovery_does_not_send_credentials_or_probe_models(
    catalog_router: BaseSettings, emulator_server: EmulatorServer,
) -> None:
    from core.ai.providers import PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS, AICapability
    from core.config.models import AITunnelProviderConfig, CloudRuFoundationConfig

    supplier = FastAPI()
    calls: list[str] = []

    @supplier.api_route("/{section:path}", methods=["GET", "POST"])
    async def read(section: str, request: Request) -> JsonObject:
        calls.append(section)
        assert request.method == "GET" and not request.query_params
        assert "authorization" not in request.headers and "x-linnex-service" not in request.headers
        if section == "cloud":
            if len(calls) == 1:
                raise HTTPException(status_code=503)
            return {"data": [
                {"id": "auto", "metadata": {"type": "llm", "endpoints": []}},
                {"id": "vendor/embedding-chat", "function_calling": True, "structure_output": True,
                 "context_length": 8192, "metadata": {
                    "type": "llm", "is_billable": True, "prompt_tokens_cost": 0, "generated_tokens_cost": 0,
                    "input_modalities": ["text", "image"], "output_modalities": ["text"],
                    "endpoints": [{"path": "/v1/chat/completions", "method": "POST"}],
                }},
            ]}
        return {
            "chat": {
                "hidden": {"hidden": True, "modalities": {"input": ["text"], "output": ["text"]}},
                "visible": {"modalities": {"input": ["text"], "output": ["text"]},
                            "prompt_cost": 30, "completion_cost": 120, "cache_discount": 0.5,
                            "price_tiers": [{"min_prompt_tokens": 25000, "prompt_cost": 60}]},
            },
            "images": {
                name: {"supports_generation": flag, "modalities": {"input": ["text", "image"], "output": ["image"]}}
                for name, flag in (("draw", True), ("edit-only", False))
            },
            "embeddings": {"vector": {"modalities": {"input": ["text"], "output": ["embedding"]}}},
            "rerank": {"rank": {"modalities": {"input": ["text"], "output": ["rerank"]}}},
            "videos": {"movie": {}},
        }

    with emulator_server.serve(supplier) as origin:
        catalog_router.llm.cloud_ru = CloudRuFoundationConfig(models_url=origin + "/cloud")
        catalog_router.llm.aitunnel = AITunnelProviderConfig(
            models_url=origin + "/tunnel", base_url=origin, api_key="private-test-key",
        )
        registry = create_model_catalog_adapter_registry(catalog_router)
        cloud = registry.get("cloud_ru")
        assert cloud.can_discover() and not cloud.is_configured()
        assert not {"cloud_ru", "aitunnel"} & PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS
        [record] = await cloud.list_models()
        assert record.model_id == "vendor/embedding-chat" and record.is_free is None
        assert record.supports_tools and record.supports_json_schema and record.context_length == 8192
        assert AICapability.LLM_VISION in record.capabilities and AICapability.EMBEDDING not in record.capabilities
        models = {m.model_id: m for m in await registry.get("aitunnel").list_models()}
        assert set(models) == {"hidden", "visible", "draw", "edit-only", "vector", "rank"}
        assert not models["hidden"].capabilities and not models["edit-only"].capabilities
        assert models["draw"].capabilities == (AICapability.IMAGE_GEN,)
        assert models["vector"].capabilities == (AICapability.EMBEDDING,)
        assert models["rank"].capabilities == (AICapability.RERANK,)
        assert "pricing" not in models["visible"].payload
        assert models["visible"].pricing == {
            "currency": "RUB", "input_per_million": 30, "output_per_million": 120, "cache_read_discount": 0.5,
            "tiers": [{"currency": "RUB", "min_input_tokens": 25000, "input_per_million": 60}],
        }
        assert calls == ["cloud", "cloud", "tunnel"]
