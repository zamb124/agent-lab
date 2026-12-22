"""Copy all OpenFGA grants into a fresh store for the offline NetWorkle cutover."""

import argparse
import asyncio
import json
import re

from core.authz.bootstrap import bootstrap_openfga
from core.authz.http_admin import create_store, read_store_keys, write_store_keys
from core.config import get_settings
from core.types import JsonObject


def _translate(key: JsonObject, previous_service: str) -> JsonObject:
    result = key.copy()
    for field in ("object", "user"):
        ref = key[field]
        if not isinstance(ref, str):
            raise ValueError("Expected an OpenFGA reference")
        kind, separator, identifier = ref.partition(":")
        if kind in (previous_service + "_entity", previous_service + "_namespace"):
            result[field] = "networkle" + kind[len(previous_service):] + separator + identifier
    return result


def _canonical(keys: list[JsonObject]) -> list[str]:
    return sorted(json.dumps(key, sort_keys=True) for key in keys)


async def migrate_access(
    *, api_url: str, api_token: str | None, source: str, previous_service: str
) -> tuple[str, str, int]:
    if not re.fullmatch("[a-z][a-z0-9_]{1,28}", previous_service) or previous_service == "networkle":
        raise ValueError("Provide the previous service identifier")
    if not re.fullmatch("[A-Z0-9]{26}", source):
        raise ValueError("A source store id is required")
    original = await read_store_keys(api_url=api_url, store_id=source, api_token=api_token)
    converted = [_translate(key, previous_service) for key in original]
    if converted == original:
        raise ValueError("No matching grants in source. Check service name and store")
    destination = await create_store(api_url=api_url, name="platform-networkle", api_token=api_token)
    _, model = await bootstrap_openfga(api_url=api_url, api_token=api_token, store_id=destination)
    await write_store_keys(
        api_url=api_url, store_id=destination, model_id=model, api_token=api_token, keys=converted
    )
    copied = await read_store_keys(api_url=api_url, store_id=destination, api_token=api_token)
    current = await read_store_keys(api_url=api_url, store_id=source, api_token=api_token)
    if _canonical(current) != _canonical(original) or _canonical(converted) != _canonical(copied):
        raise RuntimeError("Grants changed or copy incomplete. Leave the source store active")
    return destination, model, len(copied)


class _Options(argparse.Namespace):
    previous_service: str = ""
    source_store: str = ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--previous-service", required=True)
    _ = parser.add_argument("--source-store", required=True)
    args = _Options()
    _ = parser.parse_args(namespace=args)
    settings = get_settings().openfga
    if not settings.store_id or settings.store_id != args.source_store:
        raise ValueError("Source must match the configured OpenFGA store")
    target, model, count = asyncio.run(migrate_access(
        api_url=settings.api_url, api_token=settings.api_token, source=settings.store_id,
        previous_service=args.previous_service,
    ))
    print(f"Verified {count} grants. store_id={target} authorization_model_id={model}")


if __name__ == "__main__":
    main()
