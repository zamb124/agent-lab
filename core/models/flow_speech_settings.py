"""
Профиль речи flow / ветки: STT, TTS, VAD без секретов провайдера.

Значения совместимы с подстановкой в ``SpeechOverride`` и query voice WS.
"""

from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from core.clients.speech_override import (
    SpeechOverride,
    SpeechProviderName,
    SpeechResponseFormat,
    VADProviderName,
    speech_provider_changed,
)
from core.clients.speech_provider_catalog import validate_synthesis_output
from core.models.base import StrictBaseModel
from core.types import JsonObject, model_json_object

FLOW_SPEECH_KEY = "platform_flow_speech_layers"


class FlowSpeechSttBlock(StrictBaseModel):
    provider: SpeechProviderName | None = Field(default=None)
    model: str | None = Field(default=None, min_length=1, pattern=r"^\S+$")
    language: str | None = Field(default=None)


class FlowSpeechTtsBlock(StrictBaseModel):
    provider: SpeechProviderName | None = Field(default=None)
    model: str | None = Field(default=None, min_length=1, pattern=r"^\S+$")
    voice: str | None = Field(default=None)
    language: str | None = Field(default=None)
    response_format: SpeechResponseFormat | None = Field(default=None)
    sample_rate: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _validate_output(self) -> Self:
        validate_synthesis_output(self.provider, self.response_format, self.sample_rate)
        return self


class FlowSpeechVadBlock(StrictBaseModel):
    provider: VADProviderName | None = Field(default=None)
    sample_rate: Literal[8000, 16000] | None = None
    threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class FlowSpeechSettings(StrictBaseModel):
    stt: FlowSpeechSttBlock | None = Field(default=None)
    tts: FlowSpeechTtsBlock | None = Field(default=None)
    vad: FlowSpeechVadBlock | None = Field(default=None)

    @classmethod
    def from_metadata(cls, metadata: JsonObject | None) -> Self:
        raw = metadata.get(FLOW_SPEECH_KEY) if metadata else None
        return cls.model_validate(raw) if raw is not None else cls()

    def overlay(self, selected: FlowSpeechSettings | None) -> FlowSpeechSettings:
        if selected is None:
            return self
        return FlowSpeechSettings(
            stt=_merge(self.stt, selected.stt),
            tts=_merge(self.tts, selected.tts),
            vad=_merge(self.vad, selected.vad),
        )

    def overrides(self) -> tuple[SpeechOverride, SpeechOverride, SpeechOverride]:
        return _override(self.stt), _override(self.tts), _override(self.vad)


def _override(block: FlowSpeechSttBlock | FlowSpeechTtsBlock | FlowSpeechVadBlock | None) -> SpeechOverride:
    return SpeechOverride.model_validate(block.model_dump(exclude_none=True)) if block else SpeechOverride()


def _merge[T: (FlowSpeechSttBlock, FlowSpeechTtsBlock, FlowSpeechVadBlock)](base: T | None, selected: T | None) -> T | None:
    if selected is None:
        return base
    if base is None or speech_provider_changed(base.provider, selected.provider):
        return selected
    values = model_json_object(base, exclude_none=True)
    if isinstance(selected, FlowSpeechTtsBlock) and selected.model and selected.model != values.get("model"):
        _ = values.pop("voice", None)
    values.update({k: v for k, v in model_json_object(selected, exclude_none=True).items() if v != ""})
    return type(base).model_validate(values)
