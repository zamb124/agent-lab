"""Test stack entrypoint. Observe the real device worker without exposing a debug endpoint."""

from fastapi import Response

from apps.inference.main import app as app
from apps.inference.runtime import Key, Runtime
from apps.inference.scheduler import ExecutionStopped
from apps.inference.stt.engines import LocalSTTEngine
from apps.inference.tts.engines import LocalTTSEngine
from apps.inference.vad.engines import LocalVADEngine
from core.ai.inference_contracts import Permit
from core.models.inference_model import InferenceCatalogEntry
from core.types import JsonObject

_execute = Runtime.execute
_loaded: dict[Key, int] = {}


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
    if key not in _loaded:
        _loaded[key] = id(model)
        print(f"audio-loaded {key[0]} {key[2]} {key[3]}", flush=True)
    elif _loaded[key] != id(model):
        raise AssertionError(f"Audio weights loaded twice: {key}")


def _observed_execute(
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


Runtime.execute = _observed_execute
