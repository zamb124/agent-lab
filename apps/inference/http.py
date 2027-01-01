"""Private, single-process inference service."""

import asyncio
import hmac
import time

from fastapi import Request, Response
from linnex_native import inference_digest
from starlette.datastructures import Headers, UploadFile

from apps.inference.catalog import ModelCatalog
from apps.inference.openai_server_contracts import build_inference_v1_models_response
from apps.inference.runtime import Runtime
from apps.inference.scheduler import Overloaded
from apps.inference.worker_registry import resolved_enabled_workers
from core.ai.inference_contracts import (
    KINDS,
    MAX_AUDIO_METADATA_BYTES,
    MAX_BODY_BYTES,
    Permit,
)
from core.capabilities.tokens import verify_signed_claims
from core.config.models import InferenceChatModelEntry, InferenceTextModelEntry
from core.errors.boundary import PlatformAccessDeniedError
from core.models.inference_model import InferenceModel
from core.types import JsonObject, parse_json_object
from core.utils.background import run_with_log_context
from core.websocket import WsCommandError


async def _decode(request: Request, raw: bytes, method: str) -> tuple[JsonObject, bytes]:
    if method not in ("audio/transcriptions", "audio/vad"):
        return parse_json_object(raw), b""
    async with request.form(max_files=1, max_fields=1, max_part_size=MAX_AUDIO_METADATA_BYTES) as form:
        file = form.get("file")
        metadata = form.get("metadata")
        if not isinstance(file, UploadFile) or not isinstance(metadata, str):
            raise ValueError("Invalid upload")
        audio = await file.read()
        if not audio:
            raise ValueError("Missing audio")
        return parse_json_object(metadata.encode()), audio


def authorize(headers: Headers, method: str, runtime: Runtime, mime: str, raw: bytes) -> Permit:
    identity = runtime.replica_token.get_secret_value()
    replica = headers.getlist("x-linnex-replica")
    auth = headers.getlist("authorization")
    if (len(identity) < 32 or len(replica) != 1 or not hmac.compare_digest(replica[0].encode(), identity.encode())
            or len(auth) != 1 or not auth[0].startswith("Bearer ")):
        raise PlatformAccessDeniedError("Invalid Router grant")
    try:
        permit = verify_signed_claims(auth[0][7:], Permit, runtime.permit_issuer)
        if (permit.intent.method != method or len(raw) > MAX_BODY_BYTES
                or inference_digest(mime, raw) != permit.intent.digest):
            raise ValueError("Invalid operation")
        runtime.consume(permit)
    except (KeyError, ValueError) as exc:
        raise PlatformAccessDeniedError("Invalid Router grant") from exc
    return permit


async def _disconnected(request: Request) -> None:
    # The body and multipart form have already been consumed. No polling.
    while (await request.receive())["type"] != "http.disconnect":
        continue


async def execute(method: str, request: Request, runtime: Runtime) -> Response:
    raw = await request.body()
    try:
        permit = authorize(request.headers, method, runtime, request.headers.get("content-type", ""), raw)
    except PlatformAccessDeniedError:
        return Response(status_code=403)
    if method == "models" and permit.intent.purpose == "discovery":
        catalog = await ModelCatalog.load(enabled_kinds=resolved_enabled_workers(runtime.cfg))
        models = build_inference_v1_models_response(
            chat_entries=[e for e in catalog.entries("chat") if isinstance(e, InferenceChatModelEntry)],
            embedding_entries=[e for e in catalog.entries("embedding") if isinstance(e, InferenceTextModelEntry)],
            rerank_entries=[e for e in catalog.entries("rerank") if isinstance(e, InferenceTextModelEntry)],
            stt_model_ids=catalog.api_model_ids("stt"), tts_model_ids=catalog.api_model_ids("tts"),
            vad_model_ids=catalog.api_model_ids("vad"), created=int(time.time()), max_length=runtime.cfg.max_length,
        )
        return Response(models.model_dump_json(), media_type="application/json")
    row = await InferenceModel.by_api_model_id(permit.intent.model)
    if permit.intent.purpose == "probe":
        # A fixed dimension query targets the active resident. Resolve once on
        # its owner and pin the queue entry before scheduling, never on dequeue.
        if (method != "embeddings" or permit.generation or permit.revision or row is None
                or not row.routable or not row.artifact_revision):
            return Response(status_code=403)
        permit = permit.model_copy(update={"generation": row.generation, "revision": row.artifact_revision})
    if row is not None and permit.intent.purpose == "warmup":
        row = row.for_warmup(permit.intent.target_generation)
    status = "warming" if permit.intent.purpose == "warmup" else "ready"
    if (row is None or row.status != status or (status == "ready" and not row.routable) or row.generation != permit.generation or row.kind != KINDS.get(permit.intent.method)
            or row.artifact_revision != permit.revision or row.kind not in resolved_enabled_workers(runtime.cfg)):
        return Response(status_code=503, headers={"x-linnex-dispatch": "rejected"})
    entry = row.to_entry()
    if row.kind != "vad":
        entry = entry.model_copy(update={"revision": row.artifact_revision})
    try:
        payload, audio = await _decode(request, raw, method)
        operation = run_with_log_context(
            runtime.submit(permit, entry, payload, audio), name="inference.submit", background_kind="inference",
        )
        disconnected = run_with_log_context(
            _disconnected(request), name="inference.disconnect", background_kind="inference",
        )
        try:
            done, _ = await asyncio.wait((operation, disconnected), return_when=asyncio.FIRST_COMPLETED)
            if operation not in done:
                disconnected.result()
                return Response(status_code=499)
            response = operation.result()
        finally:
            for task in (operation, disconnected):
                if not task.done():
                    _ = task.cancel()
            _ = await asyncio.gather(operation, disconnected, return_exceptions=True)
        if response.status_code == 200 and permit.intent.purpose == "execute" and permit.intent.units is not None:
            response.headers["x-linnex-inference-units"] = str(permit.intent.units)
        return response
    except (ValueError, WsCommandError):
        return Response(status_code=422)
    except Overloaded:
        return Response(status_code=503, headers={"x-linnex-dispatch": "rejected"})
    except (TimeoutError, MemoryError):
        return Response(status_code=503)
