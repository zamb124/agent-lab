"""Private platform operations. Only Router can exchange an intent for one execution."""

import asyncio
import json
import struct
from typing import TYPE_CHECKING
from uuid import uuid4

import httpx2
import tiktoken
from linnex_native import inference_digest
from pydantic import BaseModel, Field, SecretStr

from core.ai.inference_contracts import (
    WARMUP_PREFIX,
    Intent,
    Method,
    Purpose,
    json_body,
)
from core.ai.providers import PROVIDER_INFERENCE
from core.capabilities.tokens import execution_token_exp, issue_execution_token, sign_claims
from core.config import get_settings
from core.context import get_context
from core.files.audio_probe import probe_audio_duration_ms_from_bytes
from core.http import ProxyStrategy, get_httpx_client
from core.imports import lazy_module
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.request_scope import CompanyScope
from core.secrets.signing import private_key
from core.types import JsonObject

if TYPE_CHECKING:
    import websockets
else:
    websockets = lazy_module("websockets")

PREFIX = "/internal/inference/v1"
ROUTER_READY_DELAYS = tuple(min(1 << attempt, 5) for attempt in range(11))


def router_root(provider: str = PROVIDER_INFERENCE, *, purpose: Purpose = "execute") -> str:
    # A warming replica must use the same headless service as its preflight.
    pool = "turns"
    if provider == PROVIDER_INFERENCE:
        pool = "shared" if purpose == "warmup" else "local"
    return get_settings().server.router_endpoint(pool) + PREFIX


async def wait_for_router(
    *, retry_delays: tuple[float, ...] = ROUTER_READY_DELAYS, warmup: bool = True,
) -> None:
    """Retry only readiness. A failed model request may already have executed."""
    url = get_settings().server.router_endpoint("shared" if warmup else "local") + "/ready/inference"
    last_error: httpx2.TransportError | None = None
    async with get_httpx_client(timeout=3, strategy=ProxyStrategy.DIRECT_ONLY) as client:
        async with asyncio.timeout(60):
            for delay in (0, *retry_delays):
                if delay:
                    await asyncio.sleep(delay)
                try:
                    response = await client.get(url)
                    if response.status_code == 200:
                        return
                    if response.status_code not in (502, 503, 504):
                        _ = response.raise_for_status()
                    last_error = None
                except httpx2.TransportError as exc:
                    last_error = exc
    raise TimeoutError("Router unavailable") from last_error


def count_input_tokens(texts: list[str]) -> int:
    tokenizer = tiktoken.get_encoding("cl100k_base")
    return sum(len(tokenizer.encode(text)) for text in texts)


def _text_units(method: Method, payload: JsonObject) -> int:
    inputs = payload.get("input" if method == "embeddings" else "passages")
    if isinstance(inputs, str) and method == "embeddings":
        inputs = [inputs]
    if not isinstance(inputs, list) or not inputs:
        raise ValueError("Missing text inputs")
    texts = [text for text in inputs if isinstance(text, str)]
    if len(texts) != len(inputs):
        raise ValueError("Invalid text inputs")
    if method == "rerank":
        query = payload.get("query")
        if not isinstance(query, str):
            raise ValueError("Missing rerank query")
        texts.append(query)
    return count_input_tokens(texts)


async def invoke(
    method: Method, payload: JsonObject, *, timeout: float, audio: bytes | None = None,
    purpose: Purpose = "execute", provider: str = PROVIDER_INFERENCE, byok: bool = False,
    file_name: str = "audio", content_type: str = "application/octet-stream",
    target_generation: str | None = None, balance_scope: CompanyScope | None = None,
    warmup_key: SecretStr | None = None, target_revision: str | None = None,
) -> httpx2.Response:
    model = payload.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Explicit model required")
    url = f"{router_root(provider, purpose=purpose)}/{method}"
    if audio is None:
        content_type = "application/json"
        body = json_body(payload)
    elif provider != PROVIDER_INFERENCE:
        request = httpx2.Request("POST", url, data={k: str(v) for k, v in payload.items()},
                                 files={"file": (file_name, audio, content_type)})
        body = request.read()
        content_type = request.headers["Content-Type"]
    else:
        request = httpx2.Request("POST", url, files={
            "file": ("audio", audio, "application/octet-stream"),
            "metadata": (None, json.dumps(payload, allow_nan=False), "application/json"),
        })
        body = request.read()
        content_type = request.headers["Content-Type"]
    units = None
    if purpose == "execute":
        if method in ("embeddings", "rerank"):
            units = await asyncio.to_thread(_text_units, method, payload)
        elif method == "audio/speech":
            text = payload.get("input")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Missing TTS input")
            units = len(text)
        elif method == "audio/transcriptions" and audio:
            duration = await probe_audio_duration_ms_from_bytes(audio, ".bin")
            units = (duration + 999) // 1000
        elif method == "audio/vad":
            units = 1
        else:
            raise ValueError("Missing operation input")
    intent = _intent(method, model, purpose, content_type, body, target_generation, units, provider, byok, balance_scope)
    if purpose == "warmup":
        if warmup_key is None or not target_revision or not target_generation or byok or provider != PROVIDER_INFERENCE:
            raise ValueError("Warmup requires a local artifact and a dedicated identity")
        intent.target_revision = target_revision
        token = WARMUP_PREFIX + sign_claims(intent, private_key(warmup_key.get_secret_value()))
    else:
        if warmup_key is not None or target_revision is not None:
            raise ValueError("Unexpected warmup credentials")
        token = issue_execution_token(intent)
    headers = {"Content-Type": content_type, "Authorization": f"Bearer {token}"}
    async with get_httpx_client(timeout=timeout, strategy=ProxyStrategy.DIRECT_ONLY) as client:
        return await client.post(url, content=body, headers=headers)


def _intent(method: Method, model: str, purpose: Purpose,
            content_type: str, body: bytes, target_generation: str | None = None, units: int | None = None,
            provider: str = PROVIDER_INFERENCE, byok: bool = False, balance_scope: CompanyScope | None = None) -> Intent:
    publication = None
    if balance_scope is not None:
        if not byok or method != "balance" or purpose != "balance":
            raise ValueError("Expected BYOK balance operation")
        company, principal = balance_scope.company_id, balance_scope.user_id
    elif purpose in ("execute", "cache"):
        context = get_context()
        if context is None or context.active_company is None or not context.user.user_id:
            raise ValueError("Missing inference principal")
        company = context.active_company.company_id
        principal = str(context.user.user_id)
        publication = context.visitor_scope
    else:
        company = SYSTEM_COMPANY_ID
        principal = purpose
    intent = Intent(
        publication=publication,
        exp=execution_token_exp(30), audience="router.inference", company=company, principal=principal,
        provider=provider, byok=byok, method=method, model=model, purpose=purpose, target_generation=target_generation, units=units,
        attempt=uuid4().hex, digest=inference_digest(content_type, body),
    )
    return intent


class RerankScope(BaseModel):
    generation: str = Field(min_length=1)
    scope: str = Field(pattern=r"^[a-f0-9]{64}$")


async def rerank_scope(model: str, timeout: float, *, provider: str = PROVIDER_INFERENCE, byok: bool = False) -> RerankScope:
    response = await invoke("rerank", {"model": model}, timeout=timeout, purpose="cache", provider=provider, byok=byok)
    _ = response.raise_for_status()
    return RerankScope.model_validate_json(response.content)


class VadStream:
    """Each utterance stays on its original Router connection. Never replay a frame."""

    def __init__(self, model: str, timeout: float) -> None:
        self.model: str = model
        self.timeout: float = timeout
        self.connection: websockets.ClientConnection | None = None
        self.sequence: int = 0
        self.reset: bool = False
        self.failed: bool = False

    async def close(self) -> None:
        if self.connection is not None:
            await self.connection.close()
            self.connection = None

    async def probability(self, pcm: bytes, rate: int) -> float:
        if self.failed or rate not in (8000, 16000) or len(pcm) != rate * 64 // 1000:
            raise ValueError("Invalid VAD stream or PCM frame")
        try:
            async with asyncio.timeout(min(10, self.timeout)):
                if self.connection is None:
                    intent = _intent("audio/vad/stream", self.model, "execute", "application/octet-stream", b"", units=1)
                    url = router_root().replace("https://", "wss://", 1).replace("http://", "ws://", 1)
                    self.connection = await websockets.connect(
                        url + "/audio/vad/stream", proxy=None, max_size=12, compression=None,
                        additional_headers={"Authorization": f"Bearer {issue_execution_token(intent)}"},
                    )
                await self.connection.send(struct.pack(">QB", self.sequence, self.reset) + pcm)
                self.reset = False
                packet = await self.connection.recv()
                if not isinstance(packet, bytes) or len(packet) != 12:
                    raise ValueError("Invalid VAD response")
                sequence, value = struct.unpack(">Qf", packet)
                if sequence != self.sequence or not 0 <= value <= 1:
                    raise ValueError("VAD frame mismatch")
                self.sequence += 1
                return value
        except (Exception, asyncio.CancelledError):
            self.failed = True
            await self.close()
            raise
