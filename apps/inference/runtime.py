"""Only the device worker mutates resident artifacts and executes model code."""

import gc
import heapq
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import torch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import Response
from fastapi.responses import JSONResponse
from pydantic import SecretStr

from apps.inference.catalog import ModelCatalog
from apps.inference.chat import LocalChatEngine
from apps.inference.embedding.engines import LocalEmbeddingEngine
from apps.inference.inference_http_schemas import VADSegmentsResponseBody
from apps.inference.openai_server_contracts import (
    OpenAIEmbeddingsRequest,
    RerankQueryPassagesRequest,
    build_openai_embeddings_response,
    normalize_embedding_inputs,
)
from apps.inference.reranker.engines import LocalRerankerEngine
from apps.inference.scheduler import ChatSlots, Overloaded, Scheduler, TextBatch
from apps.inference.shared import InputTooLong, resolve_torch_device
from apps.inference.stt.engines import LocalSTTEngine, STTTranscriptionInput
from apps.inference.tts.engines import LocalTTSEngine, parse_tts_body
from apps.inference.vad.engines import LocalVADEngine, VADDetectionInput
from core.ai.inference_contracts import KINDS, Permit
from core.config.models import InferenceChatModelEntry, InferenceInfraConfig, InferenceSTTModelEntry
from core.models.inference_model import (
    INFERENCE_MODEL_KINDS,
    InferenceCatalogEntry,
    InferenceModelKind,
)
from core.secrets.signing import public_key
from core.types import JsonObject
from core.utils.background import run_with_log_context

type Key = tuple[InferenceModelKind, str, str, str, str]
type Engine = LocalChatEngine | LocalEmbeddingEngine | LocalRerankerEngine | LocalSTTEngine | LocalTTSEngine | LocalVADEngine


@dataclass
class Resident:
    catalog: ModelCatalog
    engine: Engine

    def close(self) -> None:
        if isinstance(self.engine, LocalChatEngine):
            self.engine.close()


def available_ram(proc: Path, cgroup: Path) -> int | None:
    """Linux host headroom, bounded by the container's cgroup v2 limit."""
    limits: list[int] = []
    info = proc / "meminfo"
    if info.is_file():
        for line in info.read_text().splitlines():
            if line.startswith("MemAvailable:"):
                limits.append(int(line.split()[1]) * 1024)
                break
    maximum = cgroup / "memory.max"
    if maximum.is_file() and (limit := maximum.read_text().strip()) != "max":
        limits.append(int(limit) - int((cgroup / "memory.current").read_text()))
    return min(limits) if limits else None


class Runtime:
    def __init__(self, cfg: InferenceInfraConfig, *, replica_token: SecretStr, permit_public_key: str,
                 warmup_key: SecretStr) -> None:
        self.warmup_key: SecretStr = warmup_key
        self.permit_issuer: Ed25519PublicKey = public_key(permit_public_key)
        self.replica_token: SecretStr = replica_token
        self.cfg: InferenceInfraConfig = cfg
        self.devices: dict[InferenceModelKind, str] = {
            kind: resolve_torch_device(cfg, kind) for kind in INFERENCE_MODEL_KINDS
        }
        self.queue: Scheduler = Scheduler(cfg.queue_capacity, cfg.request_timeout_seconds)
        self.residents: dict[Key, Resident] = {}
        self.profiles: dict[tuple[str, str], Key] = {}
        self._used: set[str] = set()
        self._expirations: list[tuple[int, str]] = []
        self.sessions: dict[str, int] = {}
        # The worker adds failed bindings even after a caller disconnects. Only
        # the placement loop removes them, after the database acknowledges.
        self.memory_failures: dict[tuple[str, str], None] = {}

    @asynccontextmanager
    async def serving(self) -> AsyncGenerator[None]:
        """Drain in-flight work before releasing resident models, even on failure."""
        worker = run_with_log_context(self.queue.serve(), name="inference.scheduler", background_kind="startup")
        try:
            yield
        finally:
            self.queue.close()
            try:
                await worker
            finally:
                self.profiles.clear()
                if self.residents:
                    cuda = any(key[-1].startswith("cuda") for key in self.residents)
                    while self.residents:
                        self.residents.popitem()[1].close()
                    _ = gc.collect()
                    if cuda:
                        torch.cuda.empty_cache()

    def consume(self, permit: Permit) -> None:
        now = int(time.time())
        # A second permit can be minted for a still-live maintenance intent.
        # Keep the attempt until the original signature expires. No full scans.
        while self._expirations and self._expirations[0][0] <= now:
            _, expired = heapq.heappop(self._expirations)
            self._used.remove(expired)
        attempt = permit.intent.attempt
        if (not now < permit.exp <= min(now + 15, permit.intent.exp)
                or attempt in self._used or len(self._used) >= 65536):
            raise ValueError("Invalid or repeated attempt")
        self._used.add(attempt)
        heapq.heappush(self._expirations, (permit.intent.exp, attempt))

    def drop(self, model: str, generation: str | None = None) -> Response:
        for binding in self.profiles.copy():
            if binding[0] != model or (generation is not None and binding[1] != generation):
                continue
            key = self.profiles.pop(binding)
            remaining = self.profiles.copy()
            if key not in remaining.values():
                self.residents.pop(key).close()
                _ = gc.collect()
                if key[-1].startswith("cuda"):
                    torch.cuda.empty_cache()
            elif not any(alias == model and other == key for (alias, _), other in remaining.items()):
                catalog = self.residents[key].catalog
                catalog.replace(key[0], [e for e in catalog.entries(key[0]) if e.api_model_id != model])
        return Response(status_code=204)

    def check_reserve(self, device: str, required_mib: int = 0, host_mib: int = 0) -> None:
        ram = available_ram(Path("/proc"), Path("/sys/fs/cgroup"))
        cuda = device.startswith("cuda")
        ram_needed = self.cfg.ram_reserve_mib + host_mib + (0 if cuda else required_mib)
        if ram is not None and ram < ram_needed * 1024**2:
            raise MemoryError("Insufficient host memory")
        if cuda:
            free, _ = torch.cuda.mem_get_info(device)
            if free < (self.cfg.reserve_mib + required_mib) * 1024**2:
                raise MemoryError("Insufficient GPU memory")

    def _acquire(self, permit: Permit, entry: InferenceCatalogEntry) -> Engine:
        intent = permit.intent
        kind = KINDS[intent.method]
        device = self.devices[kind]
        backend = entry.backend if isinstance(entry, InferenceSTTModelEntry) else kind
        if isinstance(entry, InferenceChatModelEntry):
            backend = f"{entry.api_model_id}:{entry.sha256}:{entry.context_length}:{entry.max_tokens}:{entry.parallel_slots}"
        key = (kind, backend, entry.hf_model_id, permit.revision, device)
        binding = (intent.model, permit.generation)
        if binding in self.memory_failures:
            raise Overloaded
        if intent.purpose != "warmup" and self.profiles.get(binding) != key:
            raise Overloaded
        required = 0 if key in self.residents else self.cfg.working_set_mib.get(intent.model, 0)
        if intent.purpose == "warmup":
            if isinstance(entry, InferenceChatModelEntry) and key not in self.residents:
                self.check_reserve(device, max(required, entry.gpu_mib), entry.host_mib)
            else:
                self.check_reserve(device, required)
        elif device.startswith("cuda"):
            free, _ = torch.cuda.mem_get_info(device)
            if free < self.cfg.reserve_mib * 1024**2:
                raise Overloaded
        if self.profiles.get(binding) != key:
            _ = self.drop(*binding)
            if key not in self.residents:
                catalog = ModelCatalog({kind: [entry]})
                engine: Engine
                if isinstance(entry, InferenceChatModelEntry):
                    engine = LocalChatEngine(entry, device, timeout=self.cfg.request_timeout_seconds)
                elif kind == "vad":
                    engine = LocalVADEngine(catalog)
                elif kind == "tts":
                    engine = LocalTTSEngine(catalog, device=device)
                else:
                    engine = {
                        "embedding": LocalEmbeddingEngine, "rerank": LocalRerankerEngine,
                        "stt": LocalSTTEngine,
                    }[kind](self.cfg, catalog)
                    engine.setup(device)
                self.residents[key] = Resident(catalog, engine)
            self.profiles[binding] = key
        if isinstance(entry, InferenceChatModelEntry):
            # Immutable per-placement catalog. Concurrent decoding never rewrites it.
            return self.residents[key].engine
        catalog = self.residents[key].catalog
        others = [e for e in catalog.entries(kind) if e.api_model_id != intent.model]
        catalog.replace(kind, [*others, entry])
        return self.residents[key].engine

    @staticmethod
    def _embed(engine: LocalEmbeddingEngine, model: str, groups: list[tuple[list[str], int | None]]) -> list[Response]:
        if any(not group for group, _ in groups):
            raise ValueError("Empty batch")
        inputs = [text for group, _ in groups for text in group]
        try:
            result = engine.embed(model, inputs)
        except InputTooLong as exc:
            # The engine validates all lengths before its first forward pass.
            # Drop the whole invalid request, not its valid neighbours.
            if len(groups) == 1:
                raise
            rejected: set[int] = set()
            offset = 0
            for i, (texts, _) in enumerate(groups):
                if not exc.indices.isdisjoint(range(offset, offset + len(texts))):
                    rejected.add(i)
                offset += len(texts)
            if not rejected:
                raise
            valid = [group for i, group in enumerate(groups) if i not in rejected]
            replies = iter(Runtime._embed(engine, model, valid) if valid else [])
            return [Response(status_code=422) if i in rejected else next(replies) for i in range(len(groups))]
        vectors = iter(result.local_vectors(model, len(inputs)))
        responses: list[Response] = []
        for group, tokens in groups:
            part = result if len(groups) == 1 else build_openai_embeddings_response(
                model_id=model, vectors=[next(vectors) for _ in group],
            )
            if tokens is not None:
                part.usage = {"prompt_tokens": tokens, "total_tokens": tokens}
            responses.append(JSONResponse(part.model_dump(exclude_none=True)))
        return responses

    def _guard_memory[T](self, permit: Permit, compute: Callable[[], T], *, shared: bool = False) -> T:
        try:
            return compute()
        except (MemoryError, torch.OutOfMemoryError):
            binding = (permit.intent.model, permit.generation)
        # Leave the exception scope first. A traceback can own the last GPU tensors.
        if permit.intent.purpose != "warmup":
            self.memory_failures[binding] = None
        if not shared:
            _ = self.drop(*binding)
        raise Overloaded

    async def submit(
        self, permit: Permit, entry: InferenceCatalogEntry, payload: JsonObject, audio: bytes,
    ) -> Response:
        intent = permit.intent
        if payload.get("model") != intent.model or entry.api_model_id != intent.model:
            raise ValueError("Model mismatch")
        kind = KINDS[intent.method]
        priority = 2 if kind == "chat" else 1 if kind in {"embedding", "rerank"} else 0
        batch = None
        if intent.method == "embeddings" and intent.purpose == "execute":
            texts = normalize_embedding_inputs(OpenAIEmbeddingsRequest.model_validate(payload).input)
            if not texts:
                raise ValueError("Empty batch")

            def combine(groups: list[TextBatch]) -> list[Response]:
                engine = self._acquire(permit, entry)
                if not isinstance(engine, LocalEmbeddingEngine):
                    raise ValueError("Unexpected engine")
                return self._embed(engine, intent.model, [(group.texts, group.tokens) for group in groups])

            batch = TextBatch(
                (intent.model, permit.generation, permit.revision), texts,
                min(256, self.cfg.model_batch_size), self.cfg.max_length,
                lambda groups: self._guard_memory(permit, lambda: combine(groups)), intent.units,
            )
        slots = None
        if isinstance(entry, InferenceChatModelEntry) and intent.purpose == "execute" and entry.parallel_slots > 1:
            slots = ChatSlots((intent.model, permit.generation, permit.revision), entry.parallel_slots)
        return await self.queue.submit(
            intent.company, priority, lambda: self._guard_memory(
                permit, lambda: self.execute(permit, entry, payload, audio), shared=slots is not None,
            ), slots=slots, batch=batch, device=self.devices[KINDS[intent.method]],
            start_within=permit.exp - time.time(),
        )

    def execute(self, permit: Permit, entry: InferenceCatalogEntry, payload: JsonObject, audio: bytes) -> Response:
        model = permit.intent.model
        if payload.get("model") != model or entry.api_model_id != model:
            raise ValueError("Model mismatch")
        engine = self._acquire(permit, entry)
        if isinstance(engine, LocalChatEngine):
            return engine.complete(payload)
        if isinstance(engine, LocalEmbeddingEngine):
            request = OpenAIEmbeddingsRequest.model_validate(payload)
            return self._embed(engine, model, [(normalize_embedding_inputs(request.input), permit.intent.units)])[0]
        if isinstance(engine, LocalRerankerEngine):
            pairs = RerankQueryPassagesRequest.model_validate(payload)
            if not pairs.passages:
                raise ValueError("Empty batch")
            ranked = engine.rerank(pairs.query, pairs.passages, model)
            return JSONResponse(ranked.model_dump())
        if isinstance(engine, LocalSTTEngine):
            language = payload.get("language")
            if language is not None and not isinstance(language, str):
                raise ValueError("Invalid language")
            item = STTTranscriptionInput(model=model, language=language, audio_bytes=audio)
            text, = engine.transcribe_batch([item])
            return JSONResponse({"text": text})
        if isinstance(engine, LocalTTSEngine):
            speech = parse_tts_body(payload)
            output = engine.synthesize(
                text=speech.text, api_model_id=model, voice_override=speech.voice_override,
                response_format=speech.response_format, sample_rate_override=speech.sample_rate_override,
            )
            wav = speech.response_format == "wav"
            if not output or (wav and (not output.startswith(b"RIFF") or len(output) <= 44)):
                raise ValueError("Empty speech")
            return Response(output, media_type="audio/wav" if wav else "audio/L16")
        vad = VADDetectionInput.model_validate(payload)
        segments = engine.detect_segments(
            audio_bytes=audio, api_model_id=model, sample_rate_override=vad.sample_rate,
            threshold_override=vad.threshold,
        )
        return JSONResponse(VADSegmentsResponseBody(segments=segments).model_dump())
