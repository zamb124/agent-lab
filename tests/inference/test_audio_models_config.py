"""Pydantic-модели аудио-сущностей в InferenceInfraConfig.

Без моков и monkeypatch: реальные ``InferenceInfraConfig``,
``InferenceSTT/TTS/VADModelEntry``.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from core.config.models import (
    GIGAAM_CODE_REVISION,
    EmbeddingConfig,
    InferenceInfraConfig,
    InferenceSTTModelEntry,
    InferenceTTSModelEntry,
    InferenceVADModelEntry,
    RerankerRuntimeConfig,
)

pytestmark = pytest.mark.timeout(15)


def test_default_inference_infra_uses_qwen_embedding_and_rerank(unique_id):
    cfg = InferenceInfraConfig()
    assert cfg.rerank_models[0].hf_model_id == "Qwen/Qwen3-Reranker-0.6B"
    assert cfg.embedding_models[0].hf_model_id == "Qwen/Qwen3-Embedding-0.6B"
    assert cfg.embedding_models[0].api_model_id == "qwen/qwen3-embedding-0.6b"
    assert cfg.rerank_models[0].api_model_id == "qwen/qwen3-reranker-0.6b"
    for entry in (*cfg.embedding_models, *cfg.rerank_models):
        assert entry.revision and len(bytes.fromhex(entry.revision)) == 20
    assert cfg.backend == "transformers"
    assert cfg.max_length == 8192
    assert cfg.model_batch_size == 4


def test_rag_embedding_config_defaults_inference_qwen() -> None:
    emb = EmbeddingConfig()
    assert emb.provider == "inference"
    assert emb.api.model == "qwen/qwen3-embedding-0.6b"
    assert emb.api.dimension == 1024


def test_rag_reranker_runtime_defaults_inference() -> None:
    rr = RerankerRuntimeConfig()
    assert rr.provider == "inference"
    assert rr.api is not None


def test_default_stt_entry_has_gigaam_backend_and_revision(unique_id):
    cfg = InferenceInfraConfig()
    assert len(cfg.stt_models) >= 1
    default = next(
        m for m in cfg.stt_models if m.api_model_id == cfg.stt_models[0].api_model_id
    )
    assert default.backend == "gigaam"
    assert default.hf_model_id == "ai-sage/GigaAM-v3"
    assert default.revision and len(default.revision) == 40


def test_default_tts_entry_has_qwen_custom_voice_fields(unique_id):
    cfg = InferenceInfraConfig()
    default = next(
        m for m in cfg.tts_models if m.api_model_id == cfg.tts_models[0].api_model_id
    )
    assert default.api_model_id == "qwen3-tts-1.7b-customvoice-ru"
    assert default.hf_model_id == "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
    assert default.voice == "serena"
    assert default.synthesis_locale == "ru"
    assert default.sample_rate == 24000
    assert default.tts_input_steps == ()


def test_tts_entry_unknown_input_step_raises(unique_id):
    with pytest.raises(ValidationError, match="unknown steps"):
        InferenceTTSModelEntry(
            api_model_id=f"t-{unique_id}",
            hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
            voice="serena",
            sample_rate=24000,
            tts_input_steps=("ru_latin_to_cyrillic", "nope"),
        )


def test_tts_entry_unknown_voice_raises(unique_id):
    with pytest.raises(ValidationError, match="allowed"):
        InferenceTTSModelEntry(
            api_model_id=f"t-{unique_id}",
            hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
            voice="xenia",
            sample_rate=24000,
        )


def test_tts_entry_voice_case_normalized(unique_id):
    entry = InferenceTTSModelEntry(
        api_model_id=f"t-{unique_id}",
        hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
        voice="  SERENA ",
        sample_rate=24000,
    )
    assert entry.voice == "serena"


def test_tts_entry_unsupported_synthesis_locale_raises(unique_id):
    with pytest.raises(ValidationError, match="synthesis_locale"):
        InferenceTTSModelEntry(
            api_model_id=f"t-{unique_id}",
            hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
            voice="serena",
            synthesis_locale="uk",
            sample_rate=24000,
        )


def test_tts_entry_synthesis_locale_normalized(unique_id):
    entry = InferenceTTSModelEntry(
        api_model_id=f"t-{unique_id}",
        hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
        voice="serena",
        synthesis_locale="RU-ru",
        sample_rate=24000,
    )
    assert entry.synthesis_locale == "ru"


def test_tts_entry_instruct_trimmed_and_none_if_blank(unique_id):
    entry = InferenceTTSModelEntry(
        api_model_id=f"t-{unique_id}",
        hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
        voice="serena",
        instruct="  Спокойно, медленно. ",
        sample_rate=24000,
    )
    assert entry.instruct == "Спокойно, медленно."
    blank = InferenceTTSModelEntry(
        api_model_id=f"t2-{unique_id}",
        hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
        voice="serena",
        instruct="   ",
        sample_rate=24000,
    )
    assert blank.instruct is None


def test_tts_entry_empty_input_steps_allowed(unique_id):
    entry = InferenceTTSModelEntry(
        api_model_id=f"t-{unique_id}",
        hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
        voice="serena",
        sample_rate=24000,
        tts_input_steps=(),
    )
    assert entry.tts_input_steps == ()


def test_default_vad_entry_has_silero_threshold(unique_id):
    cfg = InferenceInfraConfig()
    default = next(
        m for m in cfg.vad_models if m.api_model_id == cfg.vad_models[0].api_model_id
    )
    assert default.hf_model_id == "snakers4/silero-vad"
    assert default.sample_rate == 16000
    assert default.threshold == pytest.approx(0.5)


def test_extra_models_in_list_are_kept(unique_id):
    cfg = InferenceInfraConfig(
        stt_models=[
            InferenceSTTModelEntry(
                api_model_id=f"gigaam-{unique_id}",
                hf_model_id="ai-sage/GigaAM-v3",
                revision=GIGAAM_CODE_REVISION,
                backend="gigaam",
            ),
            InferenceSTTModelEntry(
                api_model_id=f"whisper-large-{unique_id}",
                hf_model_id="openai/whisper-large-v3",
                backend="whisper",
            ),
        ],
        )
    api_ids = [m.api_model_id for m in cfg.stt_models]
    assert f"gigaam-{unique_id}" in api_ids
    assert f"whisper-large-{unique_id}" in api_ids


def test_unknown_stt_backend_raises_validation_error(unique_id):
    with pytest.raises(ValidationError):
        InferenceSTTModelEntry(
            api_model_id=f"x-{unique_id}",
            hf_model_id="x/y",
            backend="not_a_real_backend",  # pyright: ignore[reportArgumentType]
        )


def test_vad_threshold_out_of_range_raises_validation_error(unique_id):
    with pytest.raises(ValidationError):
        InferenceVADModelEntry(
            api_model_id=f"v-{unique_id}",
            hf_model_id="x/y",
            sample_rate=16000,
            threshold=2.0,
        )


def test_tts_sample_rate_not_in_supported_ids_raises_validation_error(unique_id):
    with pytest.raises(ValidationError, match="8000"):
        InferenceTTSModelEntry(
            api_model_id=f"t-{unique_id}",
            hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
            voice="serena",
            sample_rate=999,
        )


def test_tts_entry_extra_field_forbidden(unique_id):
    with pytest.raises(ValidationError):
        InferenceTTSModelEntry.model_validate(
            {
                "api_model_id": f"t-{unique_id}",
                "hf_model_id": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
                "voice": "serena",
                "silero_bundle": "v5_5_ru",
            }
        )


def test_extra_field_in_entry_is_forbidden(unique_id):
    with pytest.raises(ValidationError):
        InferenceSTTModelEntry.model_validate(
            {
                "api_model_id": f"x-{unique_id}",
                "hf_model_id": "x/y",
                "backend": "gigaam",
                "unknown_extra_field": 123,
            }
        )
