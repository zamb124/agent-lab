"""A model ID selects exactly one profile across all capabilities."""

import pytest
from pydantic import ValidationError

from apps.inference.catalog import ModelCatalog, build_seed_entries
from core.config.models import (
    InferenceChatModelEntry,
    InferenceInfraConfig,
    InferenceTextModelEntry,
)
from core.models.inference_model import (
    INFERENCE_MODEL_KINDS,
    InferenceModelKind,
    build_inference_entry,
)


def test_independent_embedding_profiles_preserve_metadata_and_revision() -> None:
    first = InferenceTextModelEntry(
        api_model_id="first", hf_model_id="org/weights", revision="v1", dimension=128, context_length=768,
    )
    second = InferenceTextModelEntry(
        api_model_id="second", hf_model_id="org/weights", revision="v2", dimension=256, context_length=512,
    )
    cfg = InferenceInfraConfig(embedding_models=[first, second], rerank_models=[])
    catalog = ModelCatalog.from_seed(cfg)
    assert catalog.api_model_ids("embedding") == ["first", "second"]
    assert catalog.find_entry("embedding", "FIRST") == first
    assert catalog.find_entry("embedding", "second") == second
    assert catalog.entries("rerank") == ()


def test_empty_seed_has_no_implicit_models() -> None:
    cfg = InferenceInfraConfig(embedding_models=[], rerank_models=[], stt_models=[], tts_models=[], vad_models=[])
    assert build_seed_entries(cfg) == []


@pytest.mark.parametrize("kind", INFERENCE_MODEL_KINDS)
def test_duplicate_public_id_fails_before_writes(kind: InferenceModelKind) -> None:
    cfg = InferenceInfraConfig(chat_models=[InferenceChatModelEntry(
        api_model_id="test/chat", hf_model_id="org/test", revision="a" * 40,
        filename="chat.gguf", sha256="a" * 64, size_bytes=1, context_length=4096, max_tokens=512,
    )])
    entry = ModelCatalog.from_seed(cfg).entries(kind)[0]
    cfg.embedding_models.append(InferenceTextModelEntry(api_model_id=entry.api_model_id.upper(), hf_model_id="org/other"))
    with pytest.raises(ValueError, match="duplicate api_model_id"):
        _ = build_seed_entries(cfg)


def test_reranker_rejects_unused_dimension() -> None:
    cfg = InferenceInfraConfig(
        rerank_models=[InferenceTextModelEntry(api_model_id="rank", hf_model_id="org/rank", dimension=256)],
    )
    with pytest.raises(ValueError, match="dimension"):
        _ = build_seed_entries(cfg)
    with pytest.raises(ValueError, match="dimension"):
        _ = build_inference_entry(
            kind="rerank", api_model_id="rank", hf_model_id="org/rank", params={"dimension": 256},
        )


@pytest.mark.parametrize("field", ["api_model_id", "hf_model_id", "revision", "dimension", "context_length"])
def test_invalid_text_profile_fails_at_configuration(field: str) -> None:
    data: dict[str, str | int] = {"api_model_id": "embed", "hf_model_id": "org/weights"}
    data[field] = 0 if field in {"dimension", "context_length"} else " "
    with pytest.raises(ValidationError, match=field):
        _ = InferenceTextModelEntry.model_validate(data)
