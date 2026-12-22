"""Verified page citations for the private NetWorkle graph. No document text in graph rows."""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from typing import Literal

from pydantic import ValidationError

from apps.networkle.models.api import (
    MemoryImportItem,
    MemoryImportResponse,
)
from apps.networkle.models.networkle_entity import (
    MEMORY_FILE_EVIDENCE,
    MEMORY_PASSAGE_HASH,
    NetworkleEntity,
)
from apps.networkle.models.relationship import Relationship
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.clients.networkle_memory import MemoryFileEvidence
from core.clients.networkle_models import MemoryPassage, NetworkleMemoryImportArgs
from core.context import require_active_company, require_context
from core.errors.boundary import PlatformAccessDeniedError, PlatformConflictError
from core.files.checksum import compute_content_checksum_sha256
from core.files.file_ref import stored_file_ref
from core.files.models import FileRecord
from core.files.object_store.policy import visible_stored_files
from core.files.operations import read_selection
from core.files.reader.exceptions import FileReadError


def _digest(*parts: str) -> str:
    return compute_content_checksum_sha256(json.dumps(parts, ensure_ascii=False).encode())


def _stable_id(*parts: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "urn:networkle:memory:" + _digest(*parts)))


async def ensure_proof_edge(
    namespace: str, kind: Literal["supports", "supersedes"], note_id: str, target_id: str,
) -> Relationship:
    company = require_active_company().company_id
    return await Relationship.ensure_edge(Relationship(
        relationship_id=_stable_id(company, namespace, kind, note_id, target_id),
        company_id=company, namespace=namespace, relationship_type=kind,
        source_entity_id=note_id, target_entity_id=target_id,
    ))


def _fact_id(company: str, namespace: str, subject: str, digest: str) -> str:
    return _stable_id(company, namespace, "fact", subject.casefold(), digest)


def _note_id(fact_id: str, address: MemoryPassage) -> str:
    return _stable_id(fact_id, "source", address.model_dump_json())


def _address(passage: MemoryPassage) -> MemoryPassage:
    return MemoryPassage(ref=passage.ref, start=passage.start, end=passage.end)


async def _passages(
    selections: Sequence[MemoryPassage], authz: AuthzService,
) -> dict[str, str]:
    """Group spans by immutable page, verify both the storage version and rendered text."""
    ids = sorted({s.ref.file_id for s in selections})
    files = await visible_stored_files(await FileRecord.get_many(ids), authz)
    pages: dict[str, str] = {}
    excerpts: dict[str, str] = {}
    for selection in selections:
        ref = selection.ref
        record = files.get(ref.file_id)
        if not record or record.checksum != ref.checksum:
            continue
        key = ref.model_dump_json()
        if key not in pages:
            try:
                page = await read_selection(stored_file_ref(record), ref, embed_images=True)
            except FileReadError:
                continue
            if page.ref.checksum != ref.checksum or not page.text_available:
                continue
            pages[key] = page.text
        text = pages[key]
        if selection.end <= len(text):
            excerpt = text[selection.start:selection.end]
            if excerpt.strip():
                excerpts[_address(selection).model_dump_json()] = excerpt
    # Reading a long selection may overlap a move, edit or access revocation.
    current = await visible_stored_files(await FileRecord.get_many(ids), authz)
    return {
        key: excerpts[key] for s in selections
        if (key := _address(s).model_dump_json()) in excerpts
        and (live := current.get(s.ref.file_id)) and live.checksum == s.ref.checksum
    }


def _source(note: NetworkleEntity) -> MemoryFileEvidence | None:
    if note.entity_type != "note" or MEMORY_FILE_EVIDENCE not in note.attributes:
        return None
    try:
        source = MemoryFileEvidence.model_validate(note.attributes[MEMORY_FILE_EVIDENCE])
    except ValidationError:
        return None
    return source if source.note_id == note.entity_id else None


async def preview_import(request: NetworkleMemoryImportArgs, authz: AuthzService) -> MemoryImportResponse:
    company = require_active_company().company_id
    previous_ids = sorted({s.replaces for s in request.selections if s.replaces})
    previous = await NetworkleEntity.get_many(previous_ids)
    excerpts = await _passages(request.selections, authz)
    items: dict[str, MemoryImportItem] = {}
    for selection in request.selections:
        address = _address(selection)
        excerpt = excerpts.get(address.model_dump_json())
        if not excerpt:
            raise PlatformAccessDeniedError("Selected file version or passage is unavailable")
        digest = compute_content_checksum_sha256(excerpt.encode())
        fact_id = _fact_id(company, request.namespace, selection.subject, digest)
        note_id = _note_id(fact_id, address)
        if selection.replaces:
            prior_note = previous.get(selection.replaces)
            source = _source(prior_note) if prior_note is not None else None
            if (
                prior_note is None or not source or prior_note.company_id != company or prior_note.namespace != request.namespace
                or source.ref.file_id != address.ref.file_id or prior_note.name.casefold() != selection.subject.casefold()
                or source.note_id == note_id
            ):
                raise PlatformConflictError("Correction must identify an earlier passage of this file and subject")
            await authz.require_can_edit(AuthzObject.networkle_entity(source.note_id))
        item = MemoryImportItem(
            subject=selection.subject, excerpt=excerpt, fact_id=fact_id,
            evidence=MemoryFileEvidence(
                ref=address.ref, start=address.start, end=address.end, note_id=note_id, replaces=selection.replaces,
            ),
        )
        if note_id in items and items[note_id] != item:
            raise PlatformConflictError("Conflicting replacements for the same passage")
        items[note_id] = item
    if set(previous_ids).intersection(items):
        raise PlatformConflictError("A selection cannot replace another selection in the same batch")
    fingerprint = _digest(company, require_context().user.user_id, request.namespace,
                          *(item.model_dump_json() for item in items.values()))
    if request.preview_digest is not None and request.preview_digest != fingerprint:
        raise PlatformConflictError("Review the current selection before saving")
    return MemoryImportResponse(
        namespace=request.namespace, preview_digest=fingerprint, committed=False, items=list(items.values())
    )


async def current_evidence(
    facts: list[NetworkleEntity], links: dict[str, list[str]], notes: dict[str, NetworkleEntity], authz: AuthzService,
) -> dict[str, list[MemoryImportItem]]:
    """Only live, independently verified proofs. A withdrawn proof cannot silence another source."""
    candidates: dict[str, list[MemoryFileEvidence]] = {}
    for fact in facts:
        digest = fact.attributes.get(MEMORY_PASSAGE_HASH)
        if not isinstance(digest, str) or fact.entity_id != _fact_id(
            fact.company_id, fact.namespace, fact.name, digest
        ):
            continue
        for note_id in links.get(fact.entity_id, []):
            note = notes.get(note_id)
            if not note or note.namespace != fact.namespace or note.company_id != fact.company_id:
                continue
            proof = _source(note)
            if proof and _note_id(fact.entity_id, _address(proof)) == note_id:
                candidates.setdefault(fact.entity_id, []).append(proof)
    if not candidates:
        return {}
    proofs = [p for group in candidates.values() for p in group]
    history = await Relationship.incident_edges_by_entity_id(
        [p.note_id for p in proofs], relationship_types=["supersedes"]
    )
    live = [
        p for p in proofs if not any(edge.target_entity_id == p.note_id for edge in history.get(p.note_id, []))
    ]
    if not live:
        return {}
    live_ids = {proof.note_id for proof in live}
    excerpts = await _passages(live, authz)
    verified: dict[str, list[MemoryImportItem]] = {}
    for fact in facts:
        for proof in candidates.get(fact.entity_id, []):
            excerpt = excerpts.get(_address(proof).model_dump_json())
            if proof.note_id not in live_ids or not excerpt or compute_content_checksum_sha256(excerpt.encode()) != fact.attributes[MEMORY_PASSAGE_HASH]:
                continue
            verified.setdefault(fact.entity_id, []).append(MemoryImportItem(
                subject=fact.name, fact_id=fact.entity_id, evidence=proof, excerpt=excerpt,
            ))
    return verified
