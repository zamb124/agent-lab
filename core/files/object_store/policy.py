"""Одна политика доступа к байтам файла."""

from __future__ import annotations

from core.authz.models import AuthzObject, AuthzSubject
from core.authz.service import AuthzService
from core.authz.types import AuthzRelation
from core.context import require_active_company, require_context
from core.errors.boundary import PlatformAccessDeniedError
from core.files.create_spec import RUNTIME_FLOW_ID, FileSourceKind
from core.files.models import FileRecord, FileStatus
from core.files.object_store.principals import (
    AnonymousPrincipal,
    ExecutionPrincipal,
    FilePrincipal,
    SessionPrincipal,
    SignedFileGrant,
)
from core.identity.legal_access import current_workspace
from core.types import JsonObject


def _source_kind(record: FileRecord) -> FileSourceKind | None:
    raw = record.metadata.get("source_kind")
    if not isinstance(raw, str) or raw == "":
        return None
    try:
        return FileSourceKind(raw)
    except ValueError:
        return None


def _source_ref(record: FileRecord) -> JsonObject:
    raw = record.metadata.get("source_ref")
    if isinstance(raw, dict):
        return raw
    return {}


def _ref_str(ref: JsonObject, key: str) -> str | None:
    value = ref.get(key)
    if isinstance(value, str) and value != "":
        return value
    return None


def _revision_parent(record: FileRecord) -> str:
    parent = record.revision_parent_id
    if parent is None:
        raise PlatformAccessDeniedError("Invalid document revision")
    return parent


def _parent_authz_object(record: FileRecord) -> AuthzObject | None:
    if record.source_kind == FileSourceKind.DOCUMENT_REVISION:
        return AuthzObject.document_file(_revision_parent(record))
    kind = _source_kind(record)
    if kind is None:
        return None
    ref = _source_ref(record)
    if kind is FileSourceKind.OFFICE_DOCUMENT:
        return AuthzObject.document_file(record.file_id)
    channel_id = _ref_str(ref, "channel_id")
    if (
        kind
        in (
            FileSourceKind.SYNC_MESSAGE,
            FileSourceKind.SYNC_CALL_RECORDING,
            FileSourceKind.SYNC_SPEECH_SEGMENT,
            FileSourceKind.SYNC_CHANNEL_ASSET,
        )
        and channel_id is not None
    ):
        return AuthzObject.sync_channel(channel_id)
    entity_id = _ref_str(ref, "entity_id")
    if kind is FileSourceKind.NETWORKLE_ENTITY and entity_id is not None:
        return AuthzObject.networkle_entity(entity_id)
    wiki_page_id = _ref_str(ref, "wiki_page_id")
    if kind is FileSourceKind.WIKI_PAGE and wiki_page_id is not None:
        return AuthzObject.wiki_page(wiki_page_id)
    work_queue_id = _ref_str(ref, "work_queue_id")
    if kind is FileSourceKind.WORK_ITEM and work_queue_id is not None:
        return AuthzObject.work_queue(work_queue_id)
    flow_id = _ref_str(ref, "flow_id")
    if kind in (
        FileSourceKind.FLOW_ASSET,
        FileSourceKind.FLOW_SESSION,
        FileSourceKind.CODE_AGENT_SOURCE,
    ):
        if flow_id is not None and flow_id != RUNTIME_FLOW_ID and record.company_id is not None:
            return AuthzObject.flow(flow_id, company_id=record.company_id)
        return None
    mailbox_binding_id = _ref_str(ref, "mailbox_binding_id")
    if kind is FileSourceKind.MAIL_MESSAGE and mailbox_binding_id is not None:
        return AuthzObject.mailbox_binding(mailbox_binding_id)
    return None


def _is_own_flow_file(record: FileRecord, principal: ExecutionPrincipal) -> bool:
    if record.company_id != principal.company_id:
        return False
    flow_id = principal.flow_id
    kind = _source_kind(record)
    if kind == FileSourceKind.FLOW_SESSION:
        source = _source_ref(record)
        return bool(
            principal.session_id
            and _ref_str(source, "session_id") == principal.session_id
            and _ref_str(source, "flow_id") == flow_id
        )
    if kind not in (
        FileSourceKind.FLOW_ASSET,
        FileSourceKind.CODE_AGENT_SOURCE,
    ):
        return False
    owner_flow_id = _ref_str(_source_ref(record), "flow_id")
    return owner_flow_id in (None, RUNTIME_FLOW_ID, flow_id)


async def can_publish_file(
    record: FileRecord, principal: SessionPrincipal, authz: AuthzService,
) -> bool:
    """Reading a file alone does not authorize publication."""
    if principal.public_embed_session_id is not None:
        return False
    if record.company_id != principal.company_id or record.deleted_at is not None:
        return False
    if record.source_kind == FileSourceKind.DOCUMENT_REVISION:
        return False
    target = _parent_authz_object(record)
    if target is None:
        return record.uploaded_by == principal.user_id
    return await authz.can_admin(target, user_id=principal.user_id)


async def authorize_file_mutation(
    record: FileRecord,
    principal: ExecutionPrincipal,
    authz: AuthzService | None,
) -> None:
    """A public download or read grant never authorizes a write."""
    if principal.public_embed_session_id is not None:
        raise PlatformAccessDeniedError("Search attachments are read-only")
    if record.source_kind == FileSourceKind.DOCUMENT_REVISION:
        raise PlatformAccessDeniedError("Document revisions are immutable")
    if record.company_id != principal.company_id:
        raise PlatformAccessDeniedError("file belongs to another company")
    if _source_kind(record) == FileSourceKind.FLOW_SESSION and _is_own_flow_file(record, principal):
        return
    user_id = principal.user_id.strip() if principal.user_id else ""
    if not user_id or user_id.startswith("flow-ui-share-"):
        raise PlatformAccessDeniedError("file is outside the current session")
    target = (
        AuthzObject.document_file(record.file_id)
        if record.catalog_id
        else _parent_authz_object(record)
    )
    if target is None:
        if record.uploaded_by == user_id:
            return
        raise PlatformAccessDeniedError("file is not owned by the current user")
    if authz is None:
        raise ValueError("File mutation requires AuthzService")
    await authz.require_can_edit(target, user_id=user_id)


def _session_view_target(record: FileRecord, principal: SessionPrincipal) -> AuthzObject:
    # A parent can grant cross-company access, e.g. membership in a shared channel.
    target = _parent_authz_object(record)
    if target is not None:
        return target
    if not record.company_id or principal.company_id != record.company_id:
        raise PlatformAccessDeniedError("file belongs to another company")
    return AuthzObject.company(record.company_id)


async def _accessible_revisions(records: list[FileRecord]) -> set[str]:
    parents = await FileRecord.get_many(sorted({_revision_parent(record) for record in records}))
    return {
        record.file_id for record in records
        if (parent := parents.get(_revision_parent(record))) is not None
        and parent.company_id == record.company_id and parent.deleted_at is None
        and parent.source_kind != FileSourceKind.DOCUMENT_REVISION
        and parent.status in (FileStatus.UPLOADED, FileStatus.READY) and not record.is_public
    }


def _matches_search_upload(record: FileRecord, principal: SessionPrincipal | ExecutionPrincipal) -> bool:
    return bool(principal.user_id and principal.public_embed_session_id
                and principal.company_id == record.company_id and record.uploaded_by == principal.user_id
                and record.source_kind == FileSourceKind.PLATFORM_AUXILIARY
                and record.metadata.get("public_embed_session_id") == principal.public_embed_session_id)


async def visible_stored_files(records: dict[str, FileRecord], authz: AuthzService) -> dict[str, FileRecord]:
    """Company-scoped selection of live files visible to the current user."""
    principal = SessionPrincipal.from_context(require_context(), require_active_company().company_id)
    candidates = {
        key: record for key, record in records.items()
        if record.company_id == principal.company_id and record.deleted_at is None
        and record.status in (FileStatus.UPLOADED, FileStatus.READY)
    }
    if principal.public_embed_session_id is not None:
        # A company ACL cannot express the ownership of a transient search upload.
        _ = await current_workspace(principal.company_id, principal.user_id)
        return {key: record for key, record in candidates.items() if record.is_public or _matches_search_upload(record, principal)}
    revisions = [r for r in candidates.values() if r.source_kind == FileSourceKind.DOCUMENT_REVISION]
    if revisions:
        available = await _accessible_revisions(revisions)
        for revision in revisions:
            if revision.file_id not in available:
                _ = candidates.pop(revision.file_id)
    targets = {
        key: _session_view_target(record, principal)
        for key, record in candidates.items() if not record.is_public
    }
    allowed = await authz.viewable_objects(list(targets.values()), user_id=principal.user_id)
    return {key: record for key, record in candidates.items() if record.is_public or targets[key] in allowed}


async def principal_can_view_file(
    record: FileRecord,
    principal: FilePrincipal,
    authz: AuthzService | None,
) -> bool:
    """True, если authorize_file пускает принципала. Отказ доступа — False."""
    try:
        await authorize_file(record, principal, authz)
    except PlatformAccessDeniedError:
        return False
    return True


async def authorize_file(
    record: FileRecord,
    principal: FilePrincipal,
    authz: AuthzService | None,
) -> None:
    if record.source_kind == FileSourceKind.DOCUMENT_REVISION:
        if isinstance(principal, SignedFileGrant) or not await _accessible_revisions([record]):
            raise PlatformAccessDeniedError("Document revision is unavailable")
    if isinstance(principal, SignedFileGrant):
        if principal.file_id != record.file_id:
            raise PlatformAccessDeniedError("signed file grant does not match file_id")
        if record.company_id is not None and principal.company_id != record.company_id:
            raise PlatformAccessDeniedError("signed file grant company does not match file")
        return
    if record.is_public:
        return
    if isinstance(principal, AnonymousPrincipal):
        raise PlatformAccessDeniedError("anonymous access requires a public file")
    if record.company_id is None or record.company_id == "":
        raise PlatformAccessDeniedError("file has no company")
    # Membership in both companies can satisfy the parent flow's FGA check.
    # Private conversation attachments still belong to the active tenant.
    if principal.company_id != record.company_id and (
        record.source_kind == FileSourceKind.FLOW_SESSION or _source_kind(record) is FileSourceKind.FLOW_SESSION
    ):
        raise PlatformAccessDeniedError("file belongs to another company")
    if isinstance(principal, SessionPrincipal | ExecutionPrincipal) and principal.public_embed_session_id is not None:
        if not _matches_search_upload(record, principal):
            raise PlatformAccessDeniedError("File outside the current public search")
        _ = await current_workspace(principal.company_id, principal.user_id)
        return
    if isinstance(principal, SessionPrincipal):
        if authz is None:
            raise ValueError("SessionPrincipal requires AuthzService")
        await authz.require_can_view(_session_view_target(record, principal), user_id=principal.user_id)
        # Downloads allow anonymous public files. A private parent can also be shared across companies.
        _ = await current_workspace(principal.company_id, principal.user_id)
        if principal.company_id != record.company_id:
            _ = await current_workspace(record.company_id)
        return
    if isinstance(principal, ExecutionPrincipal):
        target = _parent_authz_object(record)
        if target is None and principal.company_id != record.company_id:
            # Без parent-объекта FGA нечего спросить — tenant-совпадение
            # остаётся единственной границей исполнения.
            raise PlatformAccessDeniedError("file belongs to another company")
        effective_user_id = (
            principal.user_id.strip()
            if principal.user_id is not None and principal.user_id.strip() != ""
            else None
        )
        if effective_user_id is not None and not effective_user_id.startswith("flow-ui-share-"):
            if authz is None:
                raise ValueError("ExecutionPrincipal with user_id requires AuthzService")
            if _is_own_flow_file(record, principal):
                return
            if target is not None:
                await authz.require_can_view(target, user_id=effective_user_id)
                return
            await authz.require_can_view(
                AuthzObject.company(record.company_id),
                user_id=effective_user_id,
            )
            return
        if _is_own_flow_file(record, principal):
            return
        if _source_kind(record) is FileSourceKind.FLOW_SESSION:
            raise PlatformAccessDeniedError("File belongs to another session")
        if _source_kind(record) is FileSourceKind.MAIL_MESSAGE:
            raise PlatformAccessDeniedError("mail attachment requires user context")
        if target is None:
            return
        if authz is None:
            raise ValueError("ExecutionPrincipal parent check requires AuthzService")
        await authz.require(
            AuthzSubject.company_member(record.company_id),
            AuthzRelation.CAN_VIEW,
            target,
        )
        return
    if principal.company_id != record.company_id:
        raise PlatformAccessDeniedError("file belongs to another company")
