"""Реальный VAD-движок для integration-тестов."""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def shared_silero_vad_engine():
    """Session-scoped реальный VAD-движок: модель Silero загружается один раз.

    Если ``silero-vad`` или torch.hub недоступны — skip зависимых тестов.
    """
    from apps.provider_litserve.vad.engines import LocalVADEngine
    from core.config.models import (
        ProviderLitserveInfraConfig,
        ProviderLitserveVADModelEntry,
    )

    api_id = "silero-shared"
    cfg = ProviderLitserveInfraConfig(
        vad_models=[
            ProviderLitserveVADModelEntry(
                api_model_id=api_id,
                hf_model_id="snakers4/silero-vad",
                sample_rate=16000,
                threshold=0.5,
            ),
        ],
    )
    from apps.provider_litserve.catalog import ModelCatalog

    catalog = ModelCatalog.from_seed(cfg)
    engine = LocalVADEngine(cfg, catalog)
    engine.setup("cpu")

    try:
        entry = cfg.vad_models[0]
        _ = engine._ensure_model(entry)  # pyright: ignore[reportPrivateUsage] — прогрев весов до прогона
    except (RuntimeError, OSError) as exc:
        pytest.skip(f"Silero VAD недоступен в окружении теста: {exc}")
    return engine, cfg, api_id
