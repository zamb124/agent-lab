import numpy as np

from .core.models import Qwen3TTSForConditionalGeneration, Qwen3TTSProcessor

class Qwen3TTSModel:
    def __init__(
        self, model: Qwen3TTSForConditionalGeneration, processor: Qwen3TTSProcessor,
        generate_defaults: dict[str, object] | None = None,
    ) -> None: ...
    @staticmethod
    def _merge_safetensors_into_model(model: Qwen3TTSForConditionalGeneration, directory: str) -> None: ...
    def generate_custom_voice(
        self, text: str, speaker: str, language: str, instruct: str | None = None,
    ) -> tuple[list[np.ndarray], int]: ...
