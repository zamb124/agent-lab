from typing import Protocol, TypedDict

import torch

class SileroVADModel(Protocol):
    def __call__(self, audio: torch.Tensor, sample_rate: int, /) -> torch.Tensor: ...
    def reset_states(self) -> None: ...


class SpeechTimestamp(TypedDict):
    start: int
    end: int


def load_silero_vad(*, onnx: bool = ..., opset_version: int = ...) -> SileroVADModel: ...


def get_speech_timestamps(
    audio: torch.Tensor,
    model: SileroVADModel,
    *,
    threshold: float = ...,
    sampling_rate: int = ...,
) -> list[SpeechTimestamp]: ...
