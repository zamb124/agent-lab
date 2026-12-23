"""ModelCatalog.from_seed и find_entry: конфиги, негативные кейсы."""

from __future__ import annotations

import pytest

from apps.inference.catalog import ModelCatalog, build_seed_entries
from core.config.models import (
    GIGAAM_CODE_REVISION,
    InferenceInfraConfig,
    InferenceSTTModelEntry,
    InferenceTTSModelEntry,
    InferenceVADModelEntry,
)

pytestmark = pytest.mark.timeout(15)


def _pairs(entries) -> dict[str, str]:
    return {e.api_model_id: e.hf_model_id for e in entries}


def test_stt_pairs_use_api_id_as_key_and_hf_id_as_value(unique_id):
    cfg = InferenceInfraConfig(
        stt_models=[
            InferenceSTTModelEntry(
                api_model_id=f"gigaam-{unique_id}",
                hf_model_id="ai-sage/GigaAM-v3",
                revision=GIGAAM_CODE_REVISION,
            ),
            InferenceSTTModelEntry(
                api_model_id=f"whisper-{unique_id}",
                hf_model_id="openai/whisper-large-v3",
                backend="whisper",
            ),
        ],
    )
    assert _pairs(ModelCatalog.from_seed(cfg).entries("stt")) == {
        f"gigaam-{unique_id}": "ai-sage/GigaAM-v3",
        f"whisper-{unique_id}": "openai/whisper-large-v3",
    }


def test_tts_pairs_use_api_id_as_key(unique_id):
    cfg = InferenceInfraConfig(
        tts_models=[
            InferenceTTSModelEntry(
                api_model_id=f"qwen-tts-{unique_id}",
                hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
                voice="serena",
                sample_rate=24000,
            ),
        ],
    )
    assert _pairs(ModelCatalog.from_seed(cfg).entries("tts")) == {
        f"qwen-tts-{unique_id}": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
    }


def test_vad_pairs_use_api_id_as_key(unique_id):
    cfg = InferenceInfraConfig(
        vad_models=[
            InferenceVADModelEntry(
                api_model_id=f"silero-{unique_id}",
                hf_model_id="snakers4/silero-vad",
                sample_rate=16000,
                threshold=0.5,
            ),
        ],
    )
    assert _pairs(ModelCatalog.from_seed(cfg).entries("vad")) == {
        f"silero-{unique_id}": "snakers4/silero-vad"
    }


def test_duplicate_api_model_id_raises(unique_id):
    cfg = InferenceInfraConfig(
        stt_models=[
            InferenceSTTModelEntry(
                api_model_id=f"dup-{unique_id}",
                hf_model_id="x/a",
            ),
            InferenceSTTModelEntry(
                api_model_id=f"dup-{unique_id}",
                hf_model_id="x/b",
            ),
        ],
    )
    with pytest.raises(ValueError, match="duplicate api_model_id"):
        build_seed_entries(cfg)


def test_find_entry_stt_case_insensitive(unique_id):
    cfg = InferenceInfraConfig(
        stt_models=[
            InferenceSTTModelEntry(
                api_model_id=f"GigaAM-{unique_id}",
                hf_model_id="ai-sage/GigaAM-v3",
                revision=GIGAAM_CODE_REVISION,
            ),
        ],
    )
    catalog = ModelCatalog.from_seed(cfg)
    found = catalog.find_entry("stt", f"gigaam-{unique_id}")
    assert found is not None
    assert found.revision == GIGAAM_CODE_REVISION


def test_find_entry_tts_returns_none_for_unknown(unique_id):
    cfg = InferenceInfraConfig()
    catalog = ModelCatalog.from_seed(cfg)
    assert catalog.find_entry("tts", f"never-{unique_id}") is None


def test_find_entry_vad_returns_threshold(unique_id):
    cfg = InferenceInfraConfig(
        vad_models=[
            InferenceVADModelEntry(
                api_model_id=f"silero-{unique_id}",
                hf_model_id="snakers4/silero-vad",
                sample_rate=8000,
                threshold=0.7,
            ),
        ],
    )
    catalog = ModelCatalog.from_seed(cfg)
    entry = catalog.find_entry("vad", f"silero-{unique_id}")
    assert entry is not None
    assert entry.threshold == pytest.approx(0.7)
    assert entry.sample_rate == 8000
