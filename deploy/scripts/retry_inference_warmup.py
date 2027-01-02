"""Retry one failed warmup from a platform pod. A newer generation is never retried."""

import argparse
import asyncio

from core.ai.inference import wait_for_router
from core.config import get_settings
from core.db.oxyde_runtime import close_oxyde_databases, init_oxyde_databases
from core.models.inference_model import InferenceModel


async def retry_warmup(model: str, generation: str, *, apply: bool) -> None:
    url = get_settings().database.shared_url
    if not url:
        raise RuntimeError("database.shared_url is required")
    await init_oxyde_databases(default_url=url, shared_url=url)
    try:
        row = await InferenceModel.by_api_model_id(model)
        if row is None:
            raise ValueError("Unknown inference model")
        print(row.api_model_id, row.status, row.error, row.generation)
        if row.generation != generation or row.status != "failed":
            return
        if row.error != "warmup_failed":
            raise ValueError("Only failed warmups can be retried")
        await wait_for_router(warmup=False)
        if apply:
            queued = await row.request_status("pending")
            print(queued.api_model_id, queued.status)
    finally:
        await close_oxyde_databases()


class _Arguments(argparse.Namespace):
    model: str = ""
    generation: str = ""
    apply: bool = False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("model")
    _ = parser.add_argument("generation")
    _ = parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(namespace=_Arguments())
    asyncio.run(retry_warmup(args.model, args.generation, apply=args.apply))
