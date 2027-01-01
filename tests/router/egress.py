"""Shared provider and proxy sockets for Router admission and recovery tests."""

import asyncio
import json
from dataclasses import dataclass, field
from decimal import Decimal

from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_routes import RouterTarget
from core.config.models import ProxyConfig
from core.config.router_egress import ProviderEgress
from core.models.billing_resource_price import BillingResourcePrice
from core.types import JsonObject
from tests.fixtures.financial import post_test_movement
from tests.router.application import (
    application_access,
    attach_chat_provider,
    policy,
    seed_application_key,
)


async def setup_proxy(
    client: AsyncClient, auth: dict[str, str], di: FrontendDi, control: RouterControl, mode: str, proxies: list[str],
    *, endpoint: str = "http://127.0.0.1:1/v1", daily_limit: str = "1", provider_policy: ProviderEgress | None = None,
) -> tuple[RouterApplicationAccess, str]:
    managed = mode == "managed"
    grant = policy("byok" if mode == "audio" else mode)
    if managed:
        grant["daily_limit_rub"] = daily_limit
    if mode == "audio":
        grant["grants"] = {"test/chat": ["audio/transcriptions"]}
    record, secret = await seed_application_key(auth, grant)
    target = RouterTarget(
        company_id=record.company_id, project_id="support", user_id=record.created_by, model_id="test/chat",
        methods=["audio/transcriptions"] if mode == "audio" else ["chat/completions"],
        revision="rev-1", provider="openai" if managed else "custom:lab", provider_model="upstream",
        endpoint=endpoint, egress="direct" if provider_policy else "proxy",
        maximum_token_rub=Decimal(1) if managed else None,
    )
    if managed:
        _ = await post_test_movement(record.company_id, 10)
        await BillingResourcePrice.replace_catalog(record.company_id, {"llm": {"*": 0.001}})
    else:
        await attach_chat_provider(client, auth, target, capability="voice_stt" if mode == "audio" else "llm_chat")
    access = application_access(target, di, control)
    control.egress.policy.providers[target.provider] = provider_policy or "proxy"
    access.proxy = ProxyConfig(enabled=True, proxies=proxies)
    return access, secret


@dataclass
class ProxyPeer:
    status: int = 200
    audio: bool = False
    usage: JsonObject = field(default_factory=lambda: {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})
    requests: list[tuple[bytes, bytes]] = field(default_factory=list)

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            length = next(int(line.split(b":")[1]) for line in headers.lower().splitlines()
                          if line.startswith(b"content-length:"))
            self.requests.append((headers, await reader.readexactly(length)))
            if self.status == 502:
                return  # Peer disappears after accepting the entire POST.
            answer = json.dumps({"text": "hello", "usage": self.usage} if self.audio else {
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                "usage": self.usage,
            }).encode()
            writer.write(f"HTTP/1.1 {self.status} Reply\r\nContent-Type: application/json\r\nContent-Length: {len(answer)}\r\n\r\n".encode())
            writer.write(answer)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
