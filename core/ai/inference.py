"""Private platform operations. Only Router can exchange an intent for one execution."""

import asyncio
import hashlib
import json
import struct
from typing import Literal
from uuid import uuid4

import httpx2
import tiktoken
import websockets
from pydantic import BaseModel, Field

from core.ai.providers import PROVIDER_INFERENCE
from core.capabilities.tokens import SignedClaims, execution_token_exp, issue_execution_token
from core.config import get_settings
from core.context import get_context
from core.files.audio_probe import probe_audio_duration_ms_from_bytes
from core.http import ProxyStrategy, get_httpx_client
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.models.inference_model import InferenceModelKind
from core.types import JsonObject

type Purpose = Literal["execute", "discovery", "probe", "warmup", "cache"]
type Method = Literal["embeddings", "rerank", "audio/speech", "audio/transcriptions", "audio/vad", "audio/vad/stream", "models"]
KINDS: dict[Method, InferenceModelKind] = {
    "embeddings": "embedding", "rerank": "rerank", "audio/speech": "tts",
    "audio/transcriptions": "stt", "audio/vad": "vad", "audio/vad/stream": "vad",
}
PREFIX = "/internal/inference/v1"
# Router limits the complete multipart body, including metadata and framing.
MAX_BODY_BYTES = 8 * 1024**2
MAX_AUDIO_METADATA_BYTES = 64 * 1024
MAX_AUDIO_BYTES = MAX_BODY_BYTES - MAX_AUDIO_METADATA_BYTES - 1024


class Intent(SignedClaims):
    provider: str = Field(default=PROVIDER_INFERENCE, min_length=1, max_length=128)
    byok: bool = Field(default=False, strict=True)
    units: int | None = Field(default=None, strict=True, ge=0, le=2**31-1)
    target_generation: str | None = None
    audience: Literal["router.inference"]
    attempt: str = Field(pattern=r"^[0-9a-f]{32}$")
    company: str = Field(min_length=1)
    principal: str = Field(min_length=1)
    method: Method
    model: str = Field(min_length=1, max_length=256)
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    purpose: Purpose


class Permit(SignedClaims):
    audience: Literal["inference.execute"]
    intent: Intent
    generation: str
    revision: str


def json_body(payload: JsonObject) -> bytes:
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def dimension_probe(model: str) -> JsonObject:
    return {"model": model, "input": "dimension probe"}


def wire_digest(content_type: str, body: bytes) -> str:
    digest = hashlib.sha256()
    for segment in (b"router-inference-v1", content_type.encode(), body):
        digest.update(len(segment).to_bytes(8, "big"))
        digest.update(segment)
    return digest.hexdigest()


def router_root() -> str:
    return get_settings().server.get_service_url("router").rstrip("/") + PREFIX


async def wait_for_router() -> None:
    """Retry only readiness. A failed model request may already have executed."""
    url = get_settings().server.get_service_url("router").rstrip("/") + "/ready"
    last_error: httpx2.TransportError | None = None
    async with get_httpx_client(timeout=3, strategy=ProxyStrategy.DIRECT_ONLY) as client:
        async with asyncio.timeout(60):
            for attempt in range(12):
                try:
                    response = await client.get(url)
                    if response.status_code == 200:
                        return
                    if response.status_code != 503:
                        _ = response.raise_for_status()
                    last_error = None
                except httpx2.TransportError as exc:
                    last_error = exc
                if attempt < 11:
                    await asyncio.sleep(min(1 << attempt, 5))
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
    target_generation: str | None = None,
) -> httpx2.Response:
    model = payload.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Explicit model required")
    url = f"{router_root()}/{method}"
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
    intent = _intent(method, model, purpose, content_type, body, target_generation, units, provider, byok)
    headers = {"Content-Type": content_type, "Authorization": f"Bearer {issue_execution_token(intent)}"}
    async with get_httpx_client(timeout=timeout, strategy=ProxyStrategy.DIRECT_ONLY) as client:
        return await client.post(url, content=body, headers=headers)


def _intent(method: Method, model: str, purpose: Purpose,
            content_type: str, body: bytes, target_generation: str | None = None, units: int | None = None,
            provider: str = PROVIDER_INFERENCE, byok: bool = False) -> Intent:
    if purpose in ("execute", "cache"):
        context = get_context()
        if context is None or context.active_company is None or not context.user.user_id:
            raise ValueError("Missing inference principal")
        company = context.active_company.company_id
        principal = str(context.user.user_id)
    else:
        company = SYSTEM_COMPANY_ID
        principal = purpose
    intent = Intent(
        exp=execution_token_exp(30), audience="router.inference", company=company, principal=principal,
        provider=provider, byok=byok, method=method, model=model, purpose=purpose, target_generation=target_generation, units=units,
        attempt=uuid4().hex, digest=wire_digest(content_type, body),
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
