"""Verify every configured, enabled model through Router discovery."""

import asyncio

from apps.inference.catalog import build_seed_entries
from apps.inference.inference_http_schemas import V1ModelsResponseBody
from apps.inference.worker_registry import resolved_enabled_workers
from core.ai.inference import invoke, wait_for_router
from core.config import get_settings


async def check_models() -> None:
    cfg = get_settings().inference.infra
    enabled = resolved_enabled_workers(cfg)
    required = {
        entry.api_model_id: "llm_chat" if kind == "chat" else kind if kind in ("embedding", "rerank") else f"voice_{kind}"
        for kind, entry in build_seed_entries(cfg) if kind in enabled
    }
    if not required:
        return
    await wait_for_router(warmup=False)
    async with asyncio.timeout(1800 if cfg.chat_models else 300):
        while True:
            response = await invoke("models", {"model": "catalog"}, timeout=15, purpose="discovery")
            _ = response.raise_for_status()
            catalog = V1ModelsResponseBody.model_validate_json(response.content)
            published = {item.id: item.capabilities for item in catalog.data}
            missing = [
                model for model, capability in required.items()
                if capability not in (published.get(model) or ())
            ]
            if not missing:
                print("Published by Router:", ", ".join(sorted(required)))
                return
            print("Waiting for Router publication:", ", ".join(sorted(missing)), flush=True)
            await asyncio.sleep(10)


if __name__ == "__main__":
    asyncio.run(check_models())
