"""ModelCatalog: резолв api_model_id → hf_model_id для STT/TTS/VAD/embedding/rerank.

Без моков и monkeypatch: реальный ``ModelCatalog`` поверх conf-seed
(``ModelCatalog.from_seed``) и ручных ``entries``.
"""

from __future__ import annotations

import pytest

from apps.inference.catalog import ModelCatalog
from core.config.models import (
    GIGAAM_CODE_REVISION,
    InferenceSTTModelEntry,
    InferenceTTSModelEntry,
    InferenceVADModelEntry,
)
from core.models.inference_model import INFERENCE_MODEL_KINDS
from tests.inference.builders import audio_config

pytestmark = pytest.mark.timeout(15)


def test_missing_api_id_has_no_implicit_fallback(unique_id):
    catalog = ModelCatalog.from_seed(audio_config(unique_id))
    for kind in INFERENCE_MODEL_KINDS:
        assert catalog.find_entry(kind, f"unknown-{unique_id}") is None


def test_find_entry_case_insensitive(unique_id):
    catalog = ModelCatalog.from_seed(audio_config(unique_id))
    entry = catalog.find_entry("stt", f"GIGAAM-{unique_id}".upper())
    assert entry is not None
    assert entry.hf_model_id == "ai-sage/GigaAM-v3"


def test_find_entry_returns_typed_entry(unique_id):
    catalog = ModelCatalog.from_seed(audio_config(unique_id))
    stt = catalog.find_entry("stt", f"gigaam-{unique_id}")
    assert isinstance(stt, InferenceSTTModelEntry)
    assert stt.hf_model_id == "ai-sage/GigaAM-v3"
    assert stt.revision == GIGAAM_CODE_REVISION
    tts = catalog.find_entry("tts", f"qwen-tts-{unique_id}")
    assert isinstance(tts, InferenceTTSModelEntry)
    assert tts.hf_model_id == "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
    vad = catalog.find_entry("vad", f"silero-{unique_id}")
    assert isinstance(vad, InferenceVADModelEntry)
    assert vad.hf_model_id == "snakers4/silero-vad"
    assert vad.threshold == pytest.approx(0.5)


def test_from_seed_includes_embedding_and_rerank_pairs(unique_id):
    catalog = ModelCatalog.from_seed(audio_config(unique_id))
    emb_ids = catalog.api_model_ids("embedding")
    assert catalog.find_entry("embedding", emb_ids[0]) is not None
    rerank_ids = catalog.api_model_ids("rerank")
    assert catalog.find_entry("rerank", rerank_ids[0]) is not None


def test_empty_catalog_entries_and_api_model_ids(unique_id):
    catalog = ModelCatalog({})
    assert catalog.entries("stt") == ()
    assert catalog.api_model_ids("stt") == []
    assert catalog.find_entry("stt", f"x-{unique_id}") is None


def test_api_model_ids_matches_entries(unique_id):
    catalog = ModelCatalog.from_seed(audio_config(unique_id))
    assert catalog.api_model_ids("stt") == [f"gigaam-{unique_id}"]
