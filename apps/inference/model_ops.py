"""One writer per placement group. Pin downloads, warm through Router, then publish by CAS."""

import asyncio
import io
import wave
from collections.abc import AsyncIterator

import httpx2

from apps.inference.artifacts import SnapshotSpaceError, install_snapshot, release_snapshots
from apps.inference.catalog import sync_seed_entries
from apps.inference.chat import LocalChatEngine
from apps.inference.inference_http_schemas import VADSegmentsResponseBody
from apps.inference.runtime import Runtime
from apps.inference.worker_registry import resolved_enabled_workers
from core.ai.inference import ROUTER_READY_DELAYS, invoke, wait_for_router
from core.ai.inference_contracts import KINDS, Method
from core.ai.retrieval_contracts import OpenAIEmbeddingsResponseBody, RerankResponseBody
from core.logging import get_logger
from core.models.inference_model import InferenceModel, InferenceModelStatus
from core.types import JsonObject, parse_json_object
from core.utils.background import finish_background_task, run_with_log_context

logger = get_logger(__name__)


def _silence() -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(bytes(32000))
    return out.getvalue()


async def _warm(runtime: Runtime, row: InferenceModel) -> None:
    method: Method = next(method for method, kind in KINDS.items() if kind == row.kind)
    payload: JsonObject = {"model": row.api_model_id}
    audio = None
    match row.kind:
        case "chat":
            payload.update(
                messages=[{"role": "user", "content": "Return status ready."}],
                max_tokens=32, temperature=0, stream=False,
                response_format={"type": "json_schema", "json_schema": {
                    "name": "readiness", "strict": True,
                    "schema": {
                        "type": "object", "properties": {"status": {"type": "string", "enum": ["ready"]}},
                        "required": ["status"], "additionalProperties": False,
                    },
                }},
            )
        case "embedding":
            payload["input"] = "warmup"
        case "rerank":
            payload.update(query="warmup", passages=["warmup"])
        case "tts":
            payload.update(input="Проверка.", response_format="wav")
        case "stt":
            audio = _silence()
        case "vad":
            audio = bytes(32000)
            payload["sample_rate"] = 16000
    response = await invoke(
        method, payload, audio=audio, timeout=300, purpose="warmup",
        target_generation=row.generation, warmup_key=runtime.warmup_key, target_revision=row.artifact_revision,
    )
    _ = response.raise_for_status()
    _check_probe(row, response)


def _check_probe(row: InferenceModel, response: httpx2.Response) -> None:
    content = response.content
    if row.kind == "tts":
        if response.headers.get("content-type") != "audio/wav":
            raise ValueError("Invalid speech type")
        with wave.open(io.BytesIO(content), "rb") as wav:
            if not wav.getnframes() or not wav.readframes(1):
                raise ValueError("Missing speech")
        return
    if row.kind == "chat":
        choices = parse_json_object(content).get("choices")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
            raise ValueError("Expected one completion")
        message = choices[0].get("message")
        if (choices[0].get("finish_reason") != "stop" or not isinstance(message, dict)
                or not isinstance(text := message.get("content"), str) or parse_json_object(text) != {"status": "ready"}):
            raise ValueError("Invalid structured completion")
    elif row.kind == "embedding":
        result = OpenAIEmbeddingsResponseBody.model_validate_json(content)
        vector, = result.local_vectors(row.api_model_id, 1)
        dimension = row.params.get("dimension")
        if dimension is not None and len(vector) != dimension:
            raise ValueError("Embedding dimension mismatch")
    elif row.kind == "rerank":
        if len(RerankResponseBody.model_validate_json(content).scores) != 1:
            raise ValueError("Expected one score")
    elif row.kind == "vad":
        if VADSegmentsResponseBody.model_validate_json(content).segments:
            raise ValueError("Speech detected in silence")
    elif not isinstance(parse_json_object(content).get("text"), str):
        raise ValueError("Missing transcript")


async def _drop(runtime: Runtime, row: InferenceModel) -> None:
    generation = None if row.status == "deleting" else row.generation
    await runtime.queue.drain(lambda: runtime.drop(row.api_model_id, generation))


async def prepare_placement(
    runtime: Runtime, row: InferenceModel, active: InferenceModel | None = None,
    *, router_retry_delays: tuple[float, ...] = ROUTER_READY_DELAYS,
) -> None:
    async def advance(before: InferenceModelStatus, after: InferenceModelStatus, error: str | None = None) -> bool:
        if active:
            return await active.advance_replacement(before, after, target=row, error=error)
        return await row.transition(before, after, error=error)

    stage: InferenceModelStatus = "downloading"
    try:
        if row.kind not in resolved_enabled_workers(runtime.cfg):
            raise ValueError("Unsupported engine")
        if row.kind in ("embedding", "rerank") and runtime.cfg.backend == "placeholder":
            row.artifact_revision = "test"
        else:
            row.artifact_revision, row.artifact_digest = await asyncio.to_thread(install_snapshot, row, runtime.cfg)
        if await advance("downloading", "warming"):
            stage = "warming"
            # No probe has been sent yet. Return the pinned snapshot to the queue
            # so a slow control plane cannot permanently disable every model.
            try:
                await wait_for_router(retry_delays=router_retry_delays)
            except TimeoutError:
                if await advance("warming", "pending", error="router_unavailable"):
                    logger.warning("inference.router.waiting", model=row.api_model_id, generation=row.generation)
                else:
                    await release_snapshots(row.profile())
                return
            current = await InferenceModel.get(row.model_id)
            if current is None or current.for_warmup(row.generation) is None:
                await release_snapshots(row.profile())
                return
            await _warm(runtime, row)
            await asyncio.to_thread(runtime.check_reserve, runtime.devices[row.kind])
    except Exception as exc:
        if isinstance(exc, SnapshotSpaceError):
            reason = "disk_exhausted"
        elif isinstance(exc, MemoryError):
            reason = "memory_exhausted"
        else:
            reason = "download_failed" if stage == "downloading" else "warmup_failed"
        logger.warning(
            "inference.prepare.failed", model=row.api_model_id, generation=row.generation,
            stage=stage, reason=type(exc).__name__,
            status_code=exc.response.status_code if isinstance(exc, httpx2.HTTPStatusError) else None,
        )
        try:
            _ = await advance(stage, "failed", error=reason)
        finally:
            await _drop(runtime, row)
        if active:
            await release_snapshots(row.profile())
        return
    if stage != "warming":
        await release_snapshots(row.profile())
        return
    # Retry only the publication decision. A cleanup error must not replay it.
    while True:
        try:
            published = await advance("warming", "ready")
            if not published:
                current = await InferenceModel.get(row.model_id)
                published = current is not None and current.generation == row.generation and current.status == "ready"
            break
        except Exception as exc:
            logger.warning("inference.publish.retry", reason=type(exc).__name__)
            await asyncio.sleep(2)
    if not published:
        await _drop(runtime, row)
        await release_snapshots(row.profile())
        return
    if active:
        await _drop(runtime, active)
        # Publication retained the former active profile as the rollback point.
        # Only the generation displaced from that slot may now be unused.
        if active.previous:
            await release_snapshots(active.previous)


async def _delete(runtime: Runtime, row: InferenceModel) -> None:
    await _drop(runtime, row)
    if row.kind != "vad":
        await release_snapshots(row.profile(), row.candidate, row.previous, removing=row.model_id)
    _ = await row.transition("deleting", "deleted")


async def report_memory_failures(runtime: Runtime) -> None:
    for binding in runtime.memory_failures.copy():
        # A failed parallel request must not unload weights beneath another stream.
        if binding in runtime.profiles:
            await runtime.queue.drain(lambda key=binding: runtime.drop(*key))
        if await InferenceModel.fail_placement(*binding, "memory_exhausted"):
            logger.warning("inference.memory.exhausted", model=binding[0], generation=binding[1])
        del runtime.memory_failures[binding]


async def run_model_ops_loop(runtime: Runtime) -> None:
    while True:
        try:
            await report_memory_failures(runtime)
            if row := await InferenceModel.next_deletion_by_created_at_asc(set(runtime.sessions)):
                await _delete(runtime, row)
                continue
            if row := await InferenceModel.claim_next_pending_download_by_created_at_asc():
                await prepare_placement(runtime, row)
                continue
            if active := await InferenceModel.claim_replacement_by_updated_at_asc():
                await prepare_placement(runtime, active.candidate_view(), active)
                continue
        except Exception as exc:
            logger.warning("inference.operation.failed", reason=type(exc).__name__)
        await asyncio.sleep(2)


async def renew_ready(runtime: Runtime) -> None:
    while True:
        await asyncio.sleep(10)
        try:
            ready: list[str] = []
            stopped: list[tuple[str, str]] = []
            for binding, key in runtime.profiles.copy().items():
                if binding in runtime.memory_failures:
                    continue
                resident = runtime.residents.get(key)
                if resident is None:
                    continue
                if isinstance(resident.engine, LocalChatEngine) and not resident.engine.alive:
                    stopped.append(binding)
                else:
                    ready.append(binding[1])
            await InferenceModel.renew(ready)
            for model, generation in stopped:
                if await InferenceModel.fail_placement(model, generation, "engine_stopped"):
                    await runtime.queue.drain(lambda m=model, g=generation: runtime.drop(m, g))
        except Exception as exc:
            logger.warning("inference.ready.renew.failed", reason=type(exc).__name__)


async def execution(runtime: Runtime) -> AsyncIterator[None]:
    _ = await sync_seed_entries(runtime.cfg)
    _ = await InferenceModel.recover_placements()
    async with runtime.serving():
        ops = run_with_log_context(run_model_ops_loop(runtime), name="inference.placements", background_kind="polling")
        heartbeat = run_with_log_context(renew_ready(runtime), name="inference.readiness", background_kind="polling")
        try:
            yield
        finally:
            await finish_background_task(heartbeat)
            await finish_background_task(ops)
