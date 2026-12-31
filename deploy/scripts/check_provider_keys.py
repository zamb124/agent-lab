"""Read-only platform credential diagnostics inside a frontend pod.

kubectl -n platform exec -i deploy/frontend -c frontend -- /opt/venv/bin/python -B - < deploy/scripts/check_provider_keys.py
"""

import logging
import sys
from typing import cast

import httpx2

from core.ai.providers.specs import (
    BALANCE_ENDPOINTS,
    KEY_CHECK_ACCOUNTS,
    LLM_PROVIDER_DEFAULT_BASE_URLS,
    LLM_PROVIDER_DEFAULT_MODELS_URLS,
    OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER,
)
from core.config import get_settings
from core.config.llm_openai_compat import (
    collect_provider_api_keys,
    llm_provider_block,
    yandex_provider_http_headers,
)
from core.config.models import ProxyConfig, YandexLLMProviderConfig
from core.http.proxy_pool import approved_proxies


def _read(url: str, headers: dict[str, str], proxy: httpx2.Proxy | None) -> str:
    # Separate clients prevent cookies from authenticating a public catalog control.
    try:
        with httpx2.Client(trust_env=False, proxy=proxy, timeout=12, follow_redirects=False) as client:
            response = client.get(url, headers=headers)
            if not response.is_success:
                return str(response.status_code)
            body = cast(object, response.json())
    except httpx2.TimeoutException:
        return "timeout"
    except httpx2.HTTPError:
        return "transport"
    except ValueError:
        return "invalid-response"
    if isinstance(body, dict):
        payload = cast(dict[str, object], body)
        if payload.get("error") or payload.get("success") is False:
            return "provider-error"
        if any(field in body for field in ("balance", "subscription", "data", "models", "stripe_balance")):
            return "ok"
    if isinstance(body, list) and body:
        return "ok"
    return "unrecognized"


def _check(provider: str, keys: list[str], config: ProxyConfig, folder: str | None) -> None:
    # Some public model lists ignore Authorization altogether.
    account = provider in KEY_CHECK_ACCOUNTS
    url = (BALANCE_ENDPOINTS if account else LLM_PROVIDER_DEFAULT_MODELS_URLS)[provider]
    mode = config.router.egress_for(provider, url)
    proxy = None
    print(provider, "keys", len(keys), mode, "account" if account else "catalog", flush=True)
    if not keys or mode == "blocked":
        return
    if mode in {"proxy", "proxy_then_direct"}:
        approved = approved_proxies(
            config.proxies, allow_http_connect=config.router.permits_http_connect(None if account else provider, endpoint=url),
        )
        if not config.enabled or not approved:
            print(provider, "no-approved-proxy")
            return
        route = next(iter(approved.values()))
        auth = (route.username, route.password) if route.username and route.password else None
        proxy = httpx2.Proxy(route.server, auth=auth)
    base = {"x-folder-id": folder} if folder else {}
    control = _read(url, base, proxy)
    for index, key in enumerate(keys, 1):
        headers = {**base, "Authorization": ("Api-Key " if folder else "Bearer ") + key}
        result = _read(url, headers, proxy)
        if result == "ok":
            result = "authenticated" if control in {"401", "403"} else "access-unconfirmed"
        print(provider, index, result, "anonymous", control, flush=True)


def main() -> None:
    logging.disable(logging.CRITICAL)
    cfg = get_settings()
    for provider in OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER:
        block = llm_provider_block(cfg.llm, provider)
        keys = collect_provider_api_keys(block) if block else []
        if keys and block and (block.base_url or "").rstrip("/") != LLM_PROVIDER_DEFAULT_BASE_URLS[provider]:
            print(provider, "keys", len(keys), "nonstandard-url")
            continue
        folder = None
        if keys and isinstance(block, YandexLLMProviderConfig):
            if not block.folder_id:
                print(provider, "keys", len(keys), "no-folder")
                continue
            folder = yandex_provider_http_headers(block)["x-folder-id"]
        _check(provider, keys, cfg.proxy, folder)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # SDK and settings exceptions can contain the raw credential or proxy.
        sys.exit(f"Provider diagnostics stopped ({type(exc).__name__})")
