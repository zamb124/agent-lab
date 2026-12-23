"""Device selection and padded input budgets shared by the execution engines."""

import torch

from core.config.models import InferenceInfraConfig
from core.models.inference_model import InferenceModelKind


class InputTooLong(ValueError):
    """Input indices only. The texts themselves must never enter diagnostics."""

    def __init__(self, indices: set[int]) -> None:
        super().__init__("Model context exceeded")
        self.indices: set[int] = indices


def padded_batches(lengths: list[int], max_inputs: int, max_tokens: int) -> list[list[int]]:
    """Validate the entire request, then group similar lengths by padded cost."""
    if max_inputs <= 0 or max_tokens <= 0:
        raise ValueError("Invalid model batch limits")
    invalid = {i for i, length in enumerate(lengths) if length > max_tokens}
    if invalid:
        raise InputTooLong(invalid)
    batches: list[list[int]] = []
    for i in sorted(range(len(lengths)), key=lengths.__getitem__, reverse=True):
        if not batches or len(batches[-1]) >= max_inputs or lengths[batches[-1][0]] * (len(batches[-1]) + 1) > max_tokens:
            batches.append([])
        batches[-1].append(i)
    return batches


def resolve_torch_device(cfg: InferenceInfraConfig, kind: InferenceModelKind) -> str:
    if kind == "vad":
        return "cpu"
    override = {"embedding": cfg.embedding_accelerator, "rerank": cfg.rerank_accelerator}.get(kind, "auto")
    selected = cfg.accelerator if override == "auto" else override
    if selected == "auto":
        if torch.cuda.is_available():
            return "cuda:0"
        return "mps" if torch.backends.mps.is_available() else "cpu"
    return "cuda:0" if selected == "cuda" else selected


def require_cuda_when_selected(device: str) -> None:
    if device.startswith("cuda") and not torch.cuda.is_available():
        raise RuntimeError("Selected CUDA device is unavailable")
