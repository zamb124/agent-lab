"""Seed желаемого состояния каталога: ``build_seed_entries`` для STT/TTS/VAD + RAG."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from apps.inference.catalog import build_seed_entries
from core.config.models import (
    InferenceVADModelEntry,
)
from tests.fixtures.services import live_speech_entries
from tests.inference.builders import audio_config

pytestmark = pytest.mark.timeout(15)


def test_live_speech_tracks_service_specific_models(
    unique_id: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = audio_config(unique_id)
    path = tmp_path / "models.json"
    monkeypatch.setenv("AGENT_CONFIG_PATH", str(path))
    for profile in (cfg, audio_config(unique_id + "-next")):
        infra = profile.model_dump(mode="json", include={"stt_models", "tts_models"})
        path.write_text(json.dumps({"services": {"inference": {"inference": {"infra": infra}}}}))
        assert live_speech_entries() == (profile.stt_models[0], profile.tts_models[0])


def test_build_seed_entries_covers_all_five_kinds(unique_id):
    seeds = build_seed_entries(audio_config(unique_id))
    kinds = {kind for kind, _ in seeds}
    assert kinds == {"embedding", "rerank", "stt", "tts", "vad"}


def test_build_seed_entries_keeps_audio_api_ids(unique_id):
    seeds = build_seed_entries(audio_config(unique_id))
    by_kind = {}
    for kind, entry in seeds:
        by_kind.setdefault(kind, {})[entry.api_model_id] = entry.hf_model_id
    assert by_kind["stt"][f"gigaam-{unique_id}"] == "ai-sage/GigaAM-v3"
    assert by_kind["tts"][f"qwen-tts-{unique_id}"] == "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
    assert by_kind["vad"][f"silero-{unique_id}"] == "snakers4/silero-vad"


def test_build_seed_entries_includes_default_embedding_and_rerank(unique_id):
    cfg = audio_config(unique_id)
    seeds = build_seed_entries(cfg)
    emb = [e for kind, e in seeds if kind == "embedding"]
    assert emb == cfg.embedding_models
    rerank = [e for kind, e in seeds if kind == "rerank"]
    assert rerank == cfg.rerank_models


def test_vad_seed_rejects_duplicate_api_id(unique_id):
    cfg = audio_config(unique_id)
    dup = InferenceVADModelEntry(
        api_model_id=f"silero-{unique_id}",
        hf_model_id="x/other",
        sample_rate=8000,
        threshold=0.3,
    )
    cfg = cfg.model_copy(update={"vad_models": [*cfg.vad_models, dup]})
    with pytest.raises(ValueError, match="duplicate api_model_id"):
        build_seed_entries(cfg)
