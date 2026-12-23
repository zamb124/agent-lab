"""Резолв устройства для Inference при accelerator=auto."""

from __future__ import annotations

from apps.inference import shared as pl_shared
from core.config.models import InferenceInfraConfig


def test_resolve_explicit_cuda():
    cfg = InferenceInfraConfig(accelerator="cuda")
    assert pl_shared.resolve_torch_device(cfg, "stt") == "cuda:0"


def test_resolve_explicit_cpu():
    cfg = InferenceInfraConfig(accelerator="cpu")
    assert pl_shared.resolve_torch_device(cfg, "stt") == "cpu"


def test_resolve_auto_cuda(monkeypatch):
    monkeypatch.setattr(pl_shared.torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(pl_shared.torch.backends.mps, "is_available", lambda: False)
    cfg = InferenceInfraConfig(accelerator="auto")
    assert pl_shared.resolve_torch_device(cfg, "stt") == "cuda:0"


def test_resolve_auto_cpu(monkeypatch):
    monkeypatch.setattr(pl_shared.torch.cuda, "is_available", lambda: False)
    monkeypatch.setattr(pl_shared.torch.backends.mps, "is_available", lambda: False)
    cfg = InferenceInfraConfig(accelerator="auto")
    assert pl_shared.resolve_torch_device(cfg, "stt") == "cpu"


def test_resolve_embedding_device_override_cpu_follows_global_cuda():
    cfg = InferenceInfraConfig(accelerator="cuda", embedding_accelerator="cpu")
    assert pl_shared.resolve_torch_device(cfg, "embedding") == "cpu"


def test_resolve_embedding_device_auto_matches_worker():
    cfg = InferenceInfraConfig(accelerator="cuda", embedding_accelerator="auto")
    assert pl_shared.resolve_torch_device(cfg, "embedding") == "cuda:0"
