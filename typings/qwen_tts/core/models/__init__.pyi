from typing import Self

import torch

class _Talker(torch.nn.Module):
    code_predictor: torch.nn.Module

class Qwen3TTSForConditionalGeneration:
    talker: _Talker
    generate_config: dict[str, object] | None

    @classmethod
    def from_pretrained(
        cls, directory: str, *, device_map: str, dtype: torch.dtype, local_files_only: bool,
    ) -> Self: ...

class Qwen3TTSProcessor:
    @classmethod
    def from_pretrained(cls, directory: str, *, fix_mistral_regex: bool, local_files_only: bool) -> Self: ...
