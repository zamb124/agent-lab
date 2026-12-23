"""VAD clients. The model and per-session state live on the admitted replica."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import TYPE_CHECKING, override

from core.ai.inference import VadStream, invoke
from core.ai.providers import PROVIDER_INFERENCE
from core.models.voice_models import VADSegment
from core.types import JsonObject, JsonValue, parse_json_object, require_json_array

if TYPE_CHECKING:
    from core.config.models import VADProvidersConfig


def _vad_segment_from_json(value: JsonValue) -> VADSegment:
    if not isinstance(value, Mapping):
        raise ValueError("VAD inference: segments item must be a JSON object.")
    start = value.get("start")
    end = value.get("end")
    if (
        isinstance(start, bool)
        or isinstance(end, bool)
        or not isinstance(start, int | float)
        or not isinstance(end, int | float)
    ):
        raise ValueError("VAD inference: segment.start and segment.end must be numbers.")
    return VADSegment(start=float(start), end=float(end))


class BaseVADClient(ABC):
    """Базовый интерфейс VAD-клиента.

    * `detect_segments(audio_bytes, sample_rate, threshold)` — batch-детекция
      сегментов речи на куске произвольной длины. Поддерживается всеми
      реализациями.
    * `supports_streaming` / `detect_speech_prob(audio_bytes, sample_rate)` —
      опциональный **streaming** контракт: вход — ровно один фиксированный
      chunk (для silero — 512 сэмплов на 16 kHz / 256 на 8 kHz), выход —
      вероятность речи в [0.0, 1.0]. Между вызовами клиент **не** сбрасывает
      внутреннее состояние модели — это требование silero-vad v5
      (см. `https://github.com/snakers4/silero-vad/wiki/FAQ`).
    """

    @abstractmethod
    async def detect_segments(
        self,
        *,
        audio_bytes: bytes,
        sample_rate: int,
        threshold: float | None = None,
    ) -> list[VADSegment]:
        """Найти сегменты речи в `audio_bytes` (PCM-16 mono LE)."""

    @property
    def supports_streaming(self) -> bool:
        """Поддерживает ли клиент per-frame стриминг через ``detect_speech_prob``."""
        return False

    async def detect_speech_prob(
        self,
        *,
        audio_bytes: bytes,
        sample_rate: int,
    ) -> float:
        _ = audio_bytes, sample_rate
        raise NotImplementedError(
            f"{type(self).__name__}: streaming detect_speech_prob is not supported."
        )

    async def close(self) -> None:
        """Release a conversation if the client owns one."""

    def reset_streaming_state(self) -> None:
        """Сбросить состояние streaming VAD, если клиент его хранит."""


class InferenceVADClient(BaseVADClient):
    """VAD клиент `inference` (POST /v1/audio/vad)."""

    def __init__(
        self,
        *,
        model: str,
        timeout: float,
        default_threshold: float | None = None,
    ) -> None:
        if model == "":
            raise ValueError("VAD inference model cannot be empty.")
        if timeout <= 0:
            raise ValueError("VAD inference timeout must be greater than 0.")
        self._default_threshold: float | None = default_threshold
        self._model: str = model
        self._timeout: float = timeout
        self.stream: VadStream = VadStream(model, timeout)

    @override
    async def detect_segments(
        self,
        *,
        audio_bytes: bytes,
        sample_rate: int,
        threshold: float | None = None,
    ) -> list[VADSegment]:
        if not audio_bytes:
            raise ValueError("VAD inference: audio_bytes is empty.")
        if sample_rate <= 0:
            raise ValueError("VAD inference: sample_rate must be > 0.")

        payload: JsonObject = {
            "model": self._model,
            "sample_rate": sample_rate,
        }
        if threshold is None:
            threshold = self._default_threshold
        if threshold is not None:
            payload["threshold"] = threshold

        response = await invoke("audio/vad", payload, timeout=self._timeout, audio=audio_bytes)
        _ = response.raise_for_status()

        body = parse_json_object(response.content, "vad.response")
        segments_raw = require_json_array(body.get("segments"), "vad.response.segments")

        return [_vad_segment_from_json(segment) for segment in segments_raw]


    @property
    @override
    def supports_streaming(self) -> bool:
        return True

    @override
    async def detect_speech_prob(self, *, audio_bytes: bytes, sample_rate: int) -> float:
        return await self.stream.probability(audio_bytes, sample_rate)

    @override
    def reset_streaming_state(self) -> None:
        self.stream.reset = True

    @override
    async def close(self) -> None:
        await self.stream.close()


class MockVADClient(BaseVADClient):
    """VAD клиент-заглушка для тестов: batch — один сегмент; streaming prob по энергии PCM."""

    @override
    async def detect_segments(
        self,
        *,
        audio_bytes: bytes,
        sample_rate: int,
        threshold: float | None = None,
    ) -> list[VADSegment]:
        if not audio_bytes:
            return []
        n_samples = len(audio_bytes) // 2
        duration_s = n_samples / sample_rate if sample_rate > 0 else 0.0
        return [VADSegment(start=0.0, end=max(duration_s, 0.01))]

    @property
    @override
    def supports_streaming(self) -> bool:
        return True

    @override
    async def detect_speech_prob(
        self,
        *,
        audio_bytes: bytes,
        sample_rate: int,
    ) -> float:
        _ = sample_rate
        if not audio_bytes or len(audio_bytes) < 2:
            return 0.0
        samples = [
            int.from_bytes(audio_bytes[i : i + 2], "little", signed=True)
            for i in range(0, len(audio_bytes) - (len(audio_bytes) % 2), 2)
        ]
        if not samples:
            return 0.0
        peak = max(abs(s) for s in samples)
        return 1.0 if peak > 0 else 0.0


class VADClientFactory:
    """Фабрика VAD клиентов для voice_resolver."""

    @staticmethod
    def create_for_voice(
        *,
        cfg: "VADProvidersConfig",
        provider_name: str,
        model: str | None,
        timeout_s: float | None,
        threshold: float | None,
    ) -> BaseVADClient:
        """Создать клиент по уже резолвнутым параметрам."""
        if provider_name == "":
            raise ValueError("VAD provider is not set after tier resolve.")

        if provider_name == PROVIDER_INFERENCE:
            backend = cfg.inference
            if not backend.enabled:
                raise ValueError(
                    "VAD provider `inference` is disabled in `voice.vad.inference.enabled`."
                )
            chosen_model = model or cfg.default_model
            if not chosen_model:
                raise ValueError(
                    "VAD inference: model is set neither in override nor in "
                    + "`voice.vad.default_model`."
                )
            return InferenceVADClient(
                model=chosen_model,
                default_threshold=threshold,
                timeout=timeout_s if timeout_s is not None else backend.timeout_s,
            )
        if provider_name == "mock":
            return MockVADClient()

        raise ValueError(f"Unknown VAD provider: {provider_name!r}")


__all__ = [
    "BaseVADClient",
    "VADSegment",
    "InferenceVADClient",
    "MockVADClient",
    "VADClientFactory",
]
