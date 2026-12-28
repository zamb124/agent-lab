"""Test stack entrypoint. Observe the real device worker without exposing a debug endpoint."""

import gc
from threading import Lock
from weakref import WeakKeyDictionary

from fastapi import Response
from huggingface_hub.constants import HF_HUB_OFFLINE
from torch import Tensor

from apps.inference import model_ops
from apps.inference.main import app as app
from apps.inference.runtime import Runtime
from apps.inference.scheduler import ExecutionStopped
from apps.inference.stt.engines import LocalSTTEngine
from apps.inference.tts.engines import LocalTTSEngine
from apps.inference.vad.engines import LocalVADEngine
from core.ai.inference_contracts import Permit
from core.config import get_settings
from core.config.models import InferenceInfraConfig
from core.models.inference_model import InferenceCatalogEntry, InferenceModel
from core.types import JsonObject
from tests.fixtures.test_database_env import TEST_DATABASE_ENV

_execute = Runtime.execute
_loaded: WeakKeyDictionary[LocalSTTEngine | LocalTTSEngine | LocalVADEngine, int] = WeakKeyDictionary()
# VAD streams bypass Runtime.execute in production. In the test replica even a
# single frame must wait for the other model's CPU work to finish.
_device = Lock()
_stream = LocalVADEngine.create_stream_detector
_seed = model_ops.sync_seed_entries


async def _seed_test_replica(cfg: InferenceInfraConfig) -> int:
    """A previous interrupted test must not trigger automatic warmup after restart."""
    settings = get_settings()
    if (not settings.testing or cfg.backend != "placeholder" or not HF_HUB_OFFLINE
            or settings.database.shared_url != TEST_DATABASE_ENV["DATABASE__SHARED_URL"]):
        raise RuntimeError("The test replica requires an offline test stack")
    for row in await InferenceModel.list_by_created_at_desc():
        if row.kind in ("stt", "tts", "chat", "vad") and row.status not in ("deleting", "deleted"):
            _ = await row.request_status("deleting")
    return await _seed(cfg)


class _Stream:
    def __init__(self, engine: LocalVADEngine) -> None:
        self.model = _stream(engine)

    def reset_states(self) -> None:
        self.model.reset_states()

    def __call__(self, audio: Tensor, sample_rate: int, /) -> Tensor:
        with _device:
            return self.model(audio, sample_rate)


def _evict_other_speech(runtime: Runtime, permit: Permit, entry: InferenceCatalogEntry) -> None:
    """Preserve the routing profile but release the previous decoder before switching."""
    method = permit.intent.method
    if not method.startswith("audio/") and method != "chat/completions":
        return
    evicted = False
    for key, resident in runtime.residents.items():
        engine = resident.engine
        same_artifact = (key[2], key[3]) == (entry.hf_model_id, permit.revision)
        if isinstance(engine, LocalTTSEngine) and (method != "audio/speech" or not same_artifact):
            evicted |= bool(engine._models)
            engine._models.clear()
        elif isinstance(engine, LocalSTTEngine) and (method != "audio/transcriptions" or not same_artifact):
            evicted |= bool(engine._gigaam_models or engine._ctc_models or engine._whisper_pipelines)
            engine._gigaam_models.clear()
            engine._ctc_models.clear()
            engine._whisper_pipelines.clear()
        else:
            continue
        _ = _loaded.pop(engine, None)
    if evicted:
        _ = gc.collect()


def _check_residency(runtime: Runtime, permit: Permit) -> None:
    """Check the actual weights, not just the number of registered aliases."""
    key = runtime.profiles[permit.intent.model, permit.generation]
    engine = runtime.residents[key].engine
    if isinstance(engine, LocalTTSEngine):
        model, = engine._models.values()
    elif isinstance(engine, LocalSTTEngine) and key[1] == "gigaam":
        model, = engine._gigaam_models.values()
        assert callable(model.transcribe)
    elif isinstance(engine, LocalVADEngine):
        model = engine._detector
        assert model is not None
    else:
        return
    # Keep no references to discarded weights. All audio jobs use one CPU queue.
    if engine not in _loaded:
        _loaded[engine] = id(model)
        print(f"audio-loaded {key[0]} {key[2]} {key[3]}", flush=True)
    elif _loaded[engine] != id(model):
        raise AssertionError(f"Audio weights loaded twice: {key}")


def _observed_execute(
    self: Runtime, permit: Permit, entry: InferenceCatalogEntry, payload: JsonObject, audio: bytes,
) -> Response:
    with _device:
        _evict_other_speech(self, permit, entry)
        return _observe_audio(self, permit, entry, payload, audio)


def _observe_audio(
    self: Runtime, permit: Permit, entry: InferenceCatalogEntry, payload: JsonObject, audio: bytes,
) -> Response:
    intent = permit.intent
    if not intent.method.startswith("audio/"):
        return _execute(self, permit, entry, payload, audio)
    # The scheduler calls execute inside the device slot. No request bodies,
    # grants or generated data are included in the test stack's private log.
    tag = f"audio-event {intent.company} {intent.method} {intent.attempt}"
    print(f"{tag} started", flush=True)
    try:
        result = _execute(self, permit, entry, payload, audio)
    except ExecutionStopped:
        print(f"{tag} cancelled", flush=True)
        raise
    _check_residency(self, permit)
    print(f"{tag} completed", flush=True)
    return result


def _serial_stream(self: LocalVADEngine) -> _Stream:
    return _Stream(self)


model_ops.sync_seed_entries = _seed_test_replica
LocalVADEngine.create_stream_detector = _serial_stream
Runtime.execute = _observed_execute
