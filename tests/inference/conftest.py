"""Реальный VAD-движок для integration-тестов."""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def shared_silero_vad_engine():
    """Silero поставляется с зависимостями Inference и обязан загружаться локально."""
    from apps.inference.vad.engines import LocalVADEngine
    from core.config.models import (
        InferenceInfraConfig,
        InferenceVADModelEntry,
    )

    api_id = "silero-shared"
    cfg = InferenceInfraConfig(
        vad_models=[
            InferenceVADModelEntry(
                api_model_id=api_id,
                hf_model_id="snakers4/silero-vad",
                sample_rate=16000,
                threshold=0.5,
            ),
        ],
    )
    from apps.inference.catalog import ModelCatalog

    catalog = ModelCatalog.from_seed(cfg)
    engine = LocalVADEngine(catalog)

    return engine, cfg, api_id
