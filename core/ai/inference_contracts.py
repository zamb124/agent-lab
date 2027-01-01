"""Wire contract shared by Router admission, clients and Inference replicas."""

import hashlib
import json
from typing import Literal

from pydantic import Field

from core.ai.providers import PROVIDER_INFERENCE
from core.capabilities.tokens import SignedClaims
from core.models.inference_model import InferenceModelKind
from core.types import JsonObject

CHAT_PARAMETERS = (
    "tools", "tool_choice", "response_format", "structured_outputs", "temperature", "top_p", "top_k",
    "frequency_penalty", "presence_penalty", "seed", "stop", "max_tokens",
)

type Purpose = Literal["execute", "discovery", "probe", "warmup", "cache", "balance", "free_limits"]
type Method = Literal["chat/completions", "embeddings", "rerank", "audio/speech", "audio/transcriptions", "audio/vad", "audio/vad/stream", "models", "balance"]
KINDS: dict[Method, InferenceModelKind] = {
    "chat/completions": "chat",
    "embeddings": "embedding", "rerank": "rerank", "audio/speech": "tts",
    "audio/transcriptions": "stt", "audio/vad": "vad", "audio/vad/stream": "vad",
}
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
