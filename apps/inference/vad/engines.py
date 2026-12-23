"""Silero on CPU. The device worker owns one detector per artifact."""

from __future__ import annotations

import time
from copy import copy
from typing import TYPE_CHECKING, ClassVar

import torch
from pydantic import BaseModel, ConfigDict, Field
from silero_vad import get_speech_timestamps, load_silero_vad

from apps.inference.catalog import ModelCatalog
from core.config.models import (
    InferenceVADModelEntry,
)
from core.logging import get_logger
from core.models.voice_models import VADSegment

if TYPE_CHECKING:
    from silero_vad import SileroVADModel

logger = get_logger(__name__)


class VADDetectionInput(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", strict=True)

    model: str
    sample_rate: int | None = Field(default=None, gt=0)
    threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class LocalVADEngine:
    """VAD-инференс. Параметры (sample_rate/threshold) — из ``ModelCatalog``."""

    def __init__(self, catalog: ModelCatalog) -> None:
        self._catalog: ModelCatalog = catalog
        self._detector: SileroVADModel | None = None

    def _resolve_entry(self, requested_api_model_id: str) -> InferenceVADModelEntry:
        entry = self._catalog.find_entry("vad", requested_api_model_id)
        if entry is None:
            raise ValueError(
                f"VAD: unknown model {requested_api_model_id!r}; "
                + f"available: {self._catalog.api_model_ids('vad')}"
            )
        return entry

    def _ensure_model(self, entry: InferenceVADModelEntry) -> SileroVADModel:
        if self._detector is not None:
            return self._detector

        logger.info("inference.vad.api.hf", api=entry.api_model_id, hf=entry.hf_model_id)
        started = time.monotonic()
        self._detector = load_silero_vad(onnx=True, opset_version=16)
        logger.info("inference.vad.s", api_model_id=entry.api_model_id, value_1=time.monotonic() - started)
        return self._detector

    def create_stream_detector(self) -> SileroVADModel:
        """Share the warmed ONNX session. Each wrapper owns its recurrent state and audio context."""
        if self._detector is None:
            raise RuntimeError("VAD has not completed warmup")
        stream = copy(self._detector)
        stream.reset_states()
        return stream

    def detect_segments(
        self,
        *,
        audio_bytes: bytes,
        api_model_id: str,
        sample_rate_override: int | None,
        threshold_override: float | None,
    ) -> list[VADSegment]:
        entry = self._resolve_entry(api_model_id)
        sample_rate = sample_rate_override or entry.sample_rate
        if not sample_rate:
            raise ValueError(
                f"VAD: sample_rate is not set (neither in payload nor in cfg.vad_models[{api_model_id}].sample_rate)"
            )
        threshold = threshold_override if threshold_override is not None else entry.threshold
        if threshold is None:
            raise ValueError(
                f"VAD: threshold is not set in cfg.vad_models[{api_model_id}].threshold"
            )

        model = self._ensure_model(entry)

        if not audio_bytes or len(audio_bytes) % 2:
            raise ValueError("Expected non-empty PCM16")
        tensor = torch.frombuffer(bytearray(audio_bytes), dtype=torch.int16).float().div_(32768)
        timestamps = get_speech_timestamps(
            tensor,
            model,
            sampling_rate=sample_rate,
            threshold=threshold,
        )
        return [
            VADSegment(
                start=float(ts["start"]) / sample_rate,
                end=float(ts["end"]) / sample_rate,
            )
            for ts in timestamps
        ]
