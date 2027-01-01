"""NetWorkle entity/note tools — thin wrappers over NetworkleClient / LaraClient.

Tag: networkle. Namespace from session. Never invent entity_id.
networkle_create_note uses LaraClient.propose_create_note / apply_create_note.
"""

from __future__ import annotations

from typing import Literal

from apps.flows.src.services.lara_client import LaraClient
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.sandbox_tool import SandboxTool
from core.clients.networkle_models import (
    NetworkleCreateNoteArgs,
)
from core.types import JsonObject

_TAGS = ["networkle"]


@SandboxTool.declare(
    name="networkle_create_note",
    description=(
        "Создаёт заметку в NetWorkle. Передай name (заголовок), description (текст). "
        "note_date — ISO дата YYYY-MM-DD (опционально). namespace — опционально, иначе берётся из контекста. "
        "Возвращает JSON: entity, blocks (карточка для чата)."
    ),
    tags=_TAGS,
    parameters_model=NetworkleCreateNoteArgs,
    effects=["create"],
)
async def networkle_create_note(
    name: str | None = None,
    description: str | None = None,
    note_date: str | None = None,
    namespace: str | None = None,
    mode: Literal["propose", "apply"] = "propose",
    pending_action_id: str | None = None,
    idempotency_key: str | None = None,
    *,
    state: ExecutionState,
    lara_client: LaraClient,
) -> JsonObject:
    client = lara_client
    clean_note_date = str(note_date).strip() if note_date and str(note_date).strip() else None

    if mode == "propose":
        if name is None or description is None:
            raise ValueError("name and description are required for mode=propose")
        return await client.propose_create_note(
            name=name,
            description=description,
            note_date=clean_note_date,
            namespace=namespace,
            state=state,
            idempotency_key=idempotency_key,
        )

    if not pending_action_id:
        raise ValueError("pending_action_id is required for mode=apply")
    return await client.apply_create_note(
        pending_action_id=pending_action_id,
        state=state,
        idempotency_key=idempotency_key,
    )
