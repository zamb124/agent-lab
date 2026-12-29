"""System administration of model placements in the Router console."""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from apps.frontend.di import Di
from core.config import get_settings
from core.models.identity_models import User
from core.models.inference_model import (
    InferenceModel,
    InferenceModelKind,
    build_inference_entry,
)
from core.request_scope import require_system_admin
from core.types import JsonObject
from core.utils.time import InstantText, format_instant
from core.websocket import EmptyPayload, raise_invalid, raise_not_found


class LocalModelCreateRequest(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    expected_generation: str | None = Field(default=None, min_length=1)
    rollback: bool = False
    kind: InferenceModelKind = Field(description="embedding | rerank | stt | tts | vad | chat")
    hf_model_id: str
    api_model_id: str
    params: JsonObject = Field(
        default_factory=dict,
        description=(
            "Поля записи каталога сверх api/hf id (backend, revision, voice, "
            "synthesis_locale, instruct, sample_rate, threshold, dimension, …). "
            "Валидируются entry-моделью kind."
        ),
    )


class LocalModelItem(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    model_id: str
    kind: str
    hf_model_id: str
    api_model_id: str
    status: str
    artifact_revision: str | None
    generation: str | None
    routable: bool
    local_fallback: bool
    candidate_id: str | None
    candidate_status: str
    candidate_error: str | None
    candidate_source: str | None
    previous_source: str | None
    previous_revision: str | None
    error: str | None
    params: JsonObject
    created_at: InstantText
    updated_at: InstantText


class LocalModelListResponse(BaseModel):
    items: list[LocalModelItem]


class LocalModelDeleteResponse(BaseModel):
    model_id: str


def _row_to_item(row: InferenceModel) -> LocalModelItem:
    pool = get_settings().llm.platform_free_pool
    return LocalModelItem(
        model_id=row.model_id,
        kind=row.kind,
        hf_model_id=row.hf_model_id,
        api_model_id=row.api_model_id,
        status=row.status,
        artifact_revision=row.artifact_revision,
        generation=row.generation,
        routable=row.routable,
        local_fallback=row.kind == "chat" and pool.enabled and row.api_model_id == pool.local_fallback,
        candidate_id=row.candidate_id,
        candidate_status=row.candidate_status,
        candidate_error=row.candidate_error,
        candidate_source=str(row.candidate["hf_model_id"]) if row.candidate else None,
        previous_source=str(row.previous["hf_model_id"]) if row.previous else None,
        previous_revision=str(row.previous["artifact_revision"]) if row.previous else None,
        error=row.error,
        params=row.params,
        created_at=format_instant(row.created_at),
        updated_at=format_instant(row.updated_at),
    )


class LocalModelIdPayload(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")
    model_id: str = Field(min_length=1)


async def op_local_model_list(
    payload: EmptyPayload, *, user: User, di: Di,
) -> LocalModelListResponse:
    _ = payload, user
    _ = await require_system_admin(di.authz_service)
    rows = await InferenceModel.list_by_created_at_desc()
    return LocalModelListResponse(items=[_row_to_item(row) for row in rows])


async def op_local_model_create(
    payload: LocalModelCreateRequest, *, user: User, di: Di,
) -> LocalModelItem:
    _ = user
    _ = await require_system_admin(di.authz_service)
    try:
        active = None
        params = payload.params
        if payload.expected_generation:
            active = await InferenceModel.by_api_model_id(payload.api_model_id)
            if active is None or active.kind != payload.kind:
                raise ValueError("Unknown placement")
            if payload.rollback:
                return _row_to_item(await active.stage(payload.expected_generation, None))
            inherited = dict(active.params)
            if active.hf_model_id != payload.hf_model_id.strip():
                _ = inherited.pop("revision", None)
            if active.kind == "chat":
                # A replacement must declare its own placement limits, even under the same API id.
                _ = inherited.pop("context_length", None)
                _ = inherited.pop("max_tokens", None)
                _ = inherited.pop("parallel_slots", None)
                if "parallel_slots" in params:
                    _ = inherited.pop("gpu_mib", None)
                    _ = inherited.pop("host_mib", None)
            params = {**inherited, **params}
        elif payload.rollback:
            raise ValueError("Rollback requires the current generation")
        entry = build_inference_entry(
            kind=payload.kind,
            api_model_id=payload.api_model_id,
            hf_model_id=payload.hf_model_id,
            params=params,
        )
        if active is not None and payload.expected_generation:
            return _row_to_item(await active.stage(payload.expected_generation, entry))
        row = await InferenceModel.create_or_replace(kind=payload.kind, entry=entry)
    except ValueError as exc:
        raise_invalid(exc)
    return _row_to_item(row)


async def op_local_model_retry(
    payload: LocalModelIdPayload, *, user: User, di: Di,
) -> LocalModelItem:
    _ = user
    model_id = payload.model_id
    _ = await require_system_admin(di.authz_service)
    row = await InferenceModel.get(model_id)
    if row is None or row.status == "deleted":
        raise_not_found(ValueError(f"inference model not found: {model_id}"))
    if row.status != "failed":
        raise_invalid(ValueError(f"inference model is not in failed state: {model_id}"))
    try:
        row = await row.request_status("pending")
    except ValueError as exc:
        raise_invalid(exc)
    return _row_to_item(row)


async def op_local_model_remove(
    payload: LocalModelIdPayload, *, user: User, di: Di,
) -> LocalModelDeleteResponse:
    _ = user
    model_id = payload.model_id
    _ = await require_system_admin(di.authz_service)
    row = await InferenceModel.get(model_id)
    if row is None or row.status == "deleted":
        raise_not_found(ValueError(f"inference model not found: {model_id}"))
    if row.status != "deleting":
        try:
            _ = await row.request_status("deleting")
        except ValueError as exc:
            raise_invalid(exc)
    return LocalModelDeleteResponse(model_id=model_id)


class LocalModelCancelPayload(LocalModelIdPayload):
    candidate_id: str = Field(min_length=1)


async def op_local_model_cancel(
    payload: LocalModelCancelPayload, *, user: User, di: Di,
) -> LocalModelItem:
    _ = user
    _ = await require_system_admin(di.authz_service)
    row = await InferenceModel.get(payload.model_id)
    if row is None:
        raise_not_found(ValueError("Unknown placement"))
    try:
        return _row_to_item(await row.cancel_replacement(payload.candidate_id))
    except ValueError as exc:
        raise_invalid(exc)
