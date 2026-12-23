"""Enabled capabilities for this placement group."""

from core.config.models import InferenceInfraConfig
from core.models.inference_model import INFERENCE_MODEL_KINDS, InferenceModelKind


def resolved_enabled_workers(cfg: InferenceInfraConfig) -> frozenset[InferenceModelKind]:
    return frozenset(cfg.enabled_workers or INFERENCE_MODEL_KINDS)
