from __future__ import annotations

from dataclasses import dataclass

import httpx2

from core.ai.inference import invoke
from core.ai.inference_contracts import Method
from core.config.models import (
    GIGAAM_CODE_REVISION,
    InferenceInfraConfig,
    InferenceSTTModelEntry,
    InferenceTTSModelEntry,
    InferenceVADModelEntry,
)
from core.context import reset_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject, parse_json_object


def audio_config(unique_id: str) -> InferenceInfraConfig:
    return InferenceInfraConfig(
        stt_models=[
            InferenceSTTModelEntry(
                api_model_id=f"gigaam-{unique_id}",
                hf_model_id="ai-sage/GigaAM-v3",
                revision=GIGAAM_CODE_REVISION,
            ),
        ],
        tts_models=[
            InferenceTTSModelEntry(
                api_model_id=f"qwen-tts-{unique_id}",
                hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
                voice="serena",
                sample_rate=24000,
            ),
        ],
        vad_models=[
            InferenceVADModelEntry(
                api_model_id=f"silero-{unique_id}",
                hf_model_id="snakers4/silero-vad",
                sample_rate=16000,
                threshold=0.5,
            ),
        ],
    )


@dataclass(frozen=True)
class AudioClient:
    company: Company
    user: User

    async def request(self, method: Method, payload: JsonObject, audio: bytes | None = None) -> httpx2.Response:
        token = set_context(Context(user=self.user, active_company=self.company, channel="test"))
        try:
            response = await invoke(method, payload, audio=audio, timeout=300)
            _ = response.raise_for_status()
            return response
        finally:
            reset_context(token)


@dataclass(frozen=True)
class TTSClient(AudioClient):
    tts: InferenceTTSModelEntry

    async def synthesize(
        self, text: str, *, response_format: str = "wav", sample_rate_override: int | None = None,
        voice_override: str | None = None, model: str | None = None,
    ) -> bytes:
        response = await self.request("audio/speech", {
            "input": text, "model": model or self.tts.api_model_id, "response_format": response_format,
            "voice": voice_override, "sample_rate": sample_rate_override,
        })
        assert response.headers["content-type"] == ("audio/wav" if response_format == "wav" else "audio/L16")
        return response.content


@dataclass(frozen=True)
class STTClient(AudioClient):
    stt: InferenceSTTModelEntry

    async def transcribe(self, audio: bytes) -> str:
        response = await self.request("audio/transcriptions", {"model": self.stt.api_model_id}, audio)
        text = parse_json_object(response.content)["text"]
        assert isinstance(text, str)
        return text
