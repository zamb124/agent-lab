"""Одна политика доступа к байтам файла."""

from __future__ import annotations

from core.authz.models import AuthzObject, AuthzSubject
from core.authz.service import AuthzService
from core.authz.types import AuthzRelation
from core.errors.boundary import PlatformAccessDeniedError
from core.files.create_spec import RUNTIME_FLOW_ID, FileSourceKind
from core.files.models import FileRecord
from core.files.object_store.principals import (
    AnonymousPrincipal,
    ExecutionPrincipal,
    FilePrincipal,
    SessionPrincipal,
    SignedFileGrant,
)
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


def _parent_authz_object(record: FileRecord) -> AuthzObject | None:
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
    if kind is FileSourceKind.CRM_ENTITY and entity_id is not None:
        return AuthzObject.crm_entity(entity_id)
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


async def authorize_file_mutation(
    record: FileRecord,
    principal: ExecutionPrincipal,
    authz: AuthzService | None,
) -> None:
    """A public download or read grant never authorizes a write."""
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
    if isinstance(principal, SessionPrincipal):
        if authz is None:
            raise ValueError("SessionPrincipal requires AuthzService")
        target = _parent_authz_object(record)
        if target is not None:
            # FGA parent — единственный oracle доступа: кросс-компанейское
            # членство в канале открывает вложения без tenant-совпадения.
            await authz.require_can_view(target, user_id=principal.user_id)
            return
        if principal.company_id != record.company_id:
            raise PlatformAccessDeniedError("file belongs to another company")
        await authz.require_can_view(
            AuthzObject.company(record.company_id),
            user_id=principal.user_id,
        )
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
    return
