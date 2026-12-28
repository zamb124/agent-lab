"""Admission for real local inference. Collection must never import a model engine."""

from functools import cache
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from shutil import which
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from core.config.models import InferenceChatModelEntry, InferenceInfraConfig
    from core.models.inference_model import InferenceModelKind

MODEL_FIXTURES: dict[str, InferenceModelKind] = {
    "live_stt_ready": "stt",
    "live_tts_ready": "tts",
    "live_vad_model": "vad",
    "live_chat_model": "chat",
    "live_embedding_model": "embedding",
    "live_rerank_model": "rerank",
}
MISSING_MODEL = "Local model unavailable: "
MODEL_SKIP_PROPERTY = "linnex.missing_model"


def required_models(item: pytest.Item) -> list[InferenceModelKind]:
    if not isinstance(item, pytest.Function):
        return []
    return [kind for fixture, kind in MODEL_FIXTURES.items() if fixture in item.fixturenames]


@cache
def speech_config() -> InferenceInfraConfig:
    from apps.inference.config import InferenceServiceSettings
    from core.app.factory import load_service_settings

    settings, _ = load_service_settings("inference", InferenceServiceSettings)
    return settings.inference.infra


@cache
def chat_entry() -> InferenceChatModelEntry:
    from core.config.models import InferenceChatModelEntry
    from core.types import parse_json_object, require_json_object

    if models := speech_config().chat_models:
        return models[0]
    # The release pin is the only default. Developer configs may override it.
    overlay = Path(__file__).resolve().parents[2] / "deploy/helm/agent-lab/files/app-conf.k8s-overlay.json"
    inference = require_json_object(parse_json_object(overlay.read_bytes(), "overlay")["inference"], "inference")
    release = require_json_object(inference["infra"], "infra")["chat_models"]
    if not isinstance(release, list) or not release:
        raise ValueError("Missing chat model in release overlay")
    return InferenceChatModelEntry.model_validate(release[0])


def _missing_weights(path: Path) -> str | None:
    from core.types import parse_json_object, require_json_object

    for name in ("model.safetensors", "pytorch_model.bin"):
        if (path / name).is_file():
            return None
        index = path / f"{name}.index.json"
        if index.is_file():
            data = parse_json_object(index.read_bytes(), "weights")
            mapping = require_json_object(data["weight_map"], "weight_map")
            if not mapping or not all(isinstance(value, str) for value in mapping.values()):
                raise ValueError(f"Invalid weights index {index}")
            for shard in mapping.values():
                if isinstance(shard, str) and not (path / shard).is_file():
                    return shard
            return None
    return "model weights"


def missing_snapshot_file(path: Path, kind: InferenceModelKind) -> str | None:
    required = ["config.json"]
    if kind in ("embedding", "rerank"):
        required.append("tokenizer.json")
    elif kind == "tts":
        required.extend(("vocab.json", "merges.txt", "tokenizer_config.json", "speech_tokenizer/config.json"))
    elif kind == "stt":
        required.extend(("modeling_gigaam.py", "pytorch_model.bin"))
    for filename in required:
        if not (path / filename).is_file():
            return filename
    if missing := _missing_weights(path):
        return missing
    if kind == "tts" and (missing := _missing_weights(path / "speech_tokenizer")):
        return f"speech_tokenizer/{missing}"
    return None


def unavailable(kind: InferenceModelKind) -> str | None:
    from huggingface_hub.errors import LocalEntryNotFoundError

    from apps.inference.artifacts import gguf_file, model_snapshot
    from core.config.models import (
        InferenceChatModelEntry,
        InferenceInfraConfig,
    )

    if kind == "vad":
        try:
            path = distribution("silero-vad").locate_file("silero_vad/data/silero_vad.onnx")
        except PackageNotFoundError:
            return "silero-vad"
        return None if Path(str(path)).is_file() else "silero_vad.onnx"
    if kind == "chat":
        entry = chat_entry()
    elif kind in ("stt", "tts"):
        config = speech_config()
        speech = config.stt_models if kind == "stt" else config.tts_models
        if not speech:
            return f"{kind} is not configured"
        entry = speech[0]
    else:
        cfg = InferenceInfraConfig()
        entry = cfg.embedding_models[0] if kind == "embedding" else cfg.rerank_models[0]
    label = f"{entry.hf_model_id}@{entry.revision or 'main'}"
    try:
        if isinstance(entry, InferenceChatModelEntry):
            if not gguf_file(entry).is_file():
                return f"{label} / {entry.filename}"
            return None if which("llama-server") else "llama-server"
        snapshot = Path(model_snapshot(entry.hf_model_id, entry.revision, offline=True))
    except LocalEntryNotFoundError:
        return label
    missing = missing_snapshot_file(snapshot, kind)
    return f"{label} / {missing}" if missing else None


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    # Check every dependency before starting the first placement of a multi-model test.
    missing = [reason for kind in required_models(item) if (reason := unavailable(kind))]
    if missing:
        reason = MISSING_MODEL + ", ".join(missing)
        item.user_properties.append((MODEL_SKIP_PROPERTY, reason))
        pytest.skip(reason)
