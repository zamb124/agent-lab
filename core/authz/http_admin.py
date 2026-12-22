"""Bootstrap helpers that talk to OpenFGA HTTP API for store/model."""

from __future__ import annotations

import httpx2

from core.authz.errors import AuthzUnavailable
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object


def _auth_headers(api_token: str | None) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_token:
        headers["Authorization"] = f"Bearer {api_token}"
    return headers


async def create_store(*, api_url: str, name: str, api_token: str | None) -> str:
    url = f"{api_url.rstrip('/')}/stores"
    try:
        async with httpx2.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                url,
                headers=_auth_headers(api_token),
                json={"name": name},
            )
            _ = response.raise_for_status()
            payload = parse_json_object(response.text, "openfga.response")
    except (httpx2.HTTPError, OSError, TypeError, ValueError) as exc:
        raise AuthzUnavailable(f"OpenFGA create_store failed: {exc}") from exc
    store_id = payload.get("id")
    if not isinstance(store_id, str) or not store_id:
        raise AuthzUnavailable("OpenFGA create_store response missing id")
    return store_id


async def write_authorization_model(
    *,
    api_url: str,
    store_id: str,
    api_token: str | None,
    schema_version: str,
    type_definitions: list[JsonObject],
) -> str:
    url = f"{api_url.rstrip('/')}/stores/{store_id}/authorization-models"
    body: JsonObject = {
        "schema_version": schema_version,
        "type_definitions": list(type_definitions),
    }
    try:
        async with httpx2.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                url,
                headers=_auth_headers(api_token),
                json=body,
            )
            _ = response.raise_for_status()
            payload = parse_json_object(response.text, "openfga.response")
    except (httpx2.HTTPError, OSError, TypeError, ValueError) as exc:
        raise AuthzUnavailable(f"OpenFGA write_authorization_model failed: {exc}") from exc
    model_id = payload.get("authorization_model_id")
    if not isinstance(model_id, str) or not model_id:
        raise AuthzUnavailable(
            "OpenFGA write_authorization_model missing authorization_model_id"
        )
    return model_id


async def delete_store(*, api_url: str, store_id: str, api_token: str | None) -> bool:
    """DeleteStore (OpenFGA 1.3+): True если удалён, False если уже нет (404)."""
    url = f"{api_url.rstrip('/')}/stores/{store_id}"
    try:
        async with httpx2.AsyncClient(timeout=30.0) as client:
            response = await client.delete(url, headers=_auth_headers(api_token))
    except (httpx2.HTTPError, OSError, TypeError, ValueError) as exc:
        raise AuthzUnavailable(f"OpenFGA delete_store failed: {exc}") from exc
    if response.status_code == 404:
        return False
    try:
        _ = response.raise_for_status()
    except httpx2.HTTPError as exc:
        raise AuthzUnavailable(f"OpenFGA delete_store failed: {exc}") from exc
    return True


async def read_store_keys(*, api_url: str, store_id: str, api_token: str | None) -> list[JsonObject]:
    """Read direct grants for an offline model cutover, including types unknown to the runtime."""
    url = f"{api_url.rstrip('/')}/stores/{store_id}/read"
    body: JsonObject = {"page_size": 100, "consistency": "HIGHER_CONSISTENCY"}
    keys: list[JsonObject] = []
    async with httpx2.AsyncClient(timeout=60.0, headers=_auth_headers(api_token)) as client:
        while True:
            response = await client.post(url, json=body)
            _ = response.raise_for_status()
            page = parse_json_object(response.text, "openfga.read")
            for item in require_json_array(page["tuples"], "tuples"):
                entry = require_json_object(item, "tuple")
                key = require_json_object(entry["key"], "key")
                if key.get("condition") is None:
                    _ = key.pop("condition", None)
                keys.append(key)
            token = page.get("continuation_token")
            if token in (None, ""):
                return keys
            if not isinstance(token, str) or token == body.get("continuation_token"):
                raise AuthzUnavailable("Invalid OpenFGA continuation")
            body["continuation_token"] = token


async def write_store_keys(
    *, api_url: str, store_id: str, model_id: str, api_token: str | None, keys: list[JsonObject]
) -> None:
    """Populate a newly created store. A duplicate or unsupported grant must fail the transfer."""
    url = f"{api_url.rstrip('/')}/stores/{store_id}/write"
    async with httpx2.AsyncClient(timeout=60.0, headers=_auth_headers(api_token)) as client:
        for start in range(0, len(keys), 100):
            payload = {"authorization_model_id": model_id, "writes": {"tuple_keys": keys[start:start + 100]}}
            response = await client.post(url, json=payload)
            _ = response.raise_for_status()
