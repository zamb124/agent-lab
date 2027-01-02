"""Открытие OnlyOffice-редактора, синхронизация открытых сессий и ссылки-шаринг.

`public_origin` (`scheme://host[:port]` браузера пользователя) приходит в payload:
REST-зеркало берёт его из запроса (`build_service_base_url`), WS-клиент — из
`window.location.origin`. Из него строятся URL Document Server и скачивания,
которые должен открыть именно браузер, а не внутренняя сеть сервисов.
"""

from __future__ import annotations

import asyncio

from pydantic import Field

from apps.office.di import Di
from apps.office.models.api import (
    OfficeDocumentEditorSessionResponse,
    OfficeDocumentShareResolveResponse,
    OfficeDocumentSyncRequest,
    OfficeEditorConfigResponse,
    OfficeFileEditorSyncResponse,
)
from apps.office.models.link import DocumentLink
from apps.office.realtime.operations import (
    ONLYOFFICE_COMMAND_ERROR_DETAILS,
    OfficeFileIdPayload,
    document_mutation_lock,
    editor_embed_url,
    force_save_open_editor_if_needed,
    load_binding,
    namespace_scope,
    require_binding_catalog_access,
    wait_for_file_change_after_forcesave,
)
from apps.office.services.document_type import supports_onlyoffice_viewer
from apps.office.services.file_binding_metadata import resolve_binding_metadata
from apps.office.services.viewer_access import require_attachment_access
from core.authz.models import AuthzObject
from core.context import require_context
from core.documents.catalog import DocumentCatalog
from core.files.create_spec import SYNC_SOURCE_KINDS
from core.files.models import FileRecord
from core.files.object_store.principals import SessionPrincipal
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.identity_models import User
from core.request_scope import require_company
from core.websocket import WsCommandError, raise_invalid, raise_not_found

logger = get_logger(__name__)


class OfficeEditorConfigPayload(OfficeFileIdPayload):
    public_origin: str = Field(min_length=1)


class OfficeEditorSyncPayload(OfficeDocumentSyncRequest):
    file_id: str = Field(min_length=1)


class OfficeDocumentShareResolvePayload(StrictBaseModel):
    token: str = Field(min_length=1)


def _content_type_base(file_record: FileRecord) -> str:
    return (file_record.content_type or "application/octet-stream").split(";")[0].strip()


async def _load_file(di: Di, file_id: str) -> FileRecord:
    meta = await di.files_service.get_optional(file_id)
    if meta is None:
        raise WsCommandError("not_found", "File not found", error_code='not_found')
    return meta


async def _load_company_file(di: Di, file_id: str, company_id: str) -> FileRecord:
    meta = await _load_file(di, file_id)
    if meta.company_id != company_id:
        raise WsCommandError("forbidden", "File does not belong to the company", error_code='forbidden')
    return meta


def _user_display_name(user: User) -> str:
    if user.name:
        return user.name
    if user.email:
        return user.email
    return user.user_id


async def _sync_open_editor(
    di: Di,
    *,
    file_id: str,
    checksum: str | None,
    file_size: int,
    sync_options: OfficeDocumentSyncRequest,
) -> None:
    """Сохраняет общий снимок. Клиент закрывает только собственный редактор."""
    document_key = await di.onlyoffice_sessions.join(file_id, checksum)
    if sync_options.settle_ms > 0:
        await asyncio.sleep(sync_options.settle_ms / 1000)
    force_code = await force_save_open_editor_if_needed(file_id=file_id, document_key=document_key)
    if sync_options.close and force_code == 4:
        await asyncio.sleep(1.5)
        force_code = await force_save_open_editor_if_needed(
            file_id=file_id, document_key=document_key
        )
    logger.info(
        "office.editor.sync",
        file_id=file_id,
        close=sync_options.close,
        dirty=sync_options.dirty,
        force_code=force_code,
    )
    if sync_options.close and sync_options.dirty is True and force_code in (1, 4):
        detail = ONLYOFFICE_COMMAND_ERROR_DETAILS.get(force_code, "unknown error")
        raise WsCommandError(
            "conflict",
            f"OnlyOffice did not accept pending editor changes yet: error={force_code} ({detail})",
                  error_code='conflict',
              )
    if force_code == 0:
        _ = await wait_for_file_change_after_forcesave(
            di=di,
            file_id=file_id,
            previous_checksum=checksum,
            previous_file_size=file_size,
        )


async def _table_permissions(di: Di, config: OfficeEditorConfigResponse, user_id: str) -> OfficeEditorConfigResponse:
    if config.handler != "data_table" or not config.capabilities.edit:
        return config
    if await di.authz_service.can_edit(AuthzObject.document_file(config.file_id), user_id=user_id):
        return config
    capabilities = config.capabilities.model_copy(update={"edit": False, "server_mutations": False})
    return config.model_copy(update={"capabilities": capabilities})


async def op_editor_file_config(
    payload: OfficeEditorConfigPayload,
    *,
    user: User,
    di: Di,
) -> OfficeEditorConfigResponse:
    """Конфиг редактора для файла Files API вне каталога Documents (chat/flow вложения)."""
    scope = require_company()
    context = require_context()
    meta = await _load_file(di, payload.file_id)
    viewer: SessionPrincipal | None = None
    namespace: str | None = None
    if meta.source_kind in SYNC_SOURCE_KINDS:
        viewer = SessionPrincipal(user_id=user.user_id, company_id=scope.company_id)
        await require_attachment_access(meta, viewer, di.authz_service)
    elif meta.company_id != scope.company_id:
        raise WsCommandError("forbidden", "File does not belong to the company", error_code="forbidden")
    elif meta.catalog_id is not None:
        catalog = await DocumentCatalog.get(meta.catalog_id)
        if catalog is not None and catalog.namespace.strip():
            namespace = catalog.namespace
    if not meta.company_id:
        raise WsCommandError("forbidden", "Access denied", error_code="forbidden")
    if namespace is None and context.active_namespace.strip() and viewer is None:
        namespace = context.active_namespace.strip()
    file_category, onlyoffice_document_type = resolve_binding_metadata(
        meta.original_name, _content_type_base(meta)
    )
    try:
        config = await di.viewer_service.open_config_for_file(
            public_origin=payload.public_origin,
            file_record=meta,
            company_id=meta.company_id,
            viewer=viewer,
            user_id=user.user_id,
            user_name=_user_display_name(user),
            editor_lang=di.viewer_service.default_editor_lang(context.language),
            file_category=file_category,
            onlyoffice_document_type=onlyoffice_document_type,
            namespace=namespace,
        )
        return await _table_permissions(di, config, user.user_id)
    except ValueError as exc:
        raise_invalid(exc)


async def op_editor_document_config(
    payload: OfficeEditorConfigPayload,
    *,
    user: User,
    di: Di,
) -> OfficeEditorConfigResponse:
    scope = await namespace_scope(di)
    context = require_context()
    row = await load_binding(scope, payload.file_id, allow_deleted=True)
    await require_binding_catalog_access(di, row, scope.user_id)
    meta = await _load_company_file(di, row.file_id, scope.company_id)
    try:
        config = await di.viewer_service.open_config_for_binding(
            public_origin=payload.public_origin,
            binding=row,
            file_record=meta,
            user_id=user.user_id,
            user_name=_user_display_name(user),
            editor_lang=di.viewer_service.default_editor_lang(context.language),
        )
        return await _table_permissions(di, config, user.user_id)
    except ValueError as exc:
        raise_invalid(exc)


async def op_editor_file_sync(
    payload: OfficeEditorSyncPayload,
    *,
    user: User,
    di: Di,
) -> OfficeFileEditorSyncResponse:
    _ = user
    scope = require_company()
    async with document_mutation_lock(di, payload.file_id):
        meta = await _load_company_file(di, payload.file_id, scope.company_id)
        if meta.source_kind in SYNC_SOURCE_KINDS:
            raise WsCommandError("forbidden", "Attachments are read-only", error_code="forbidden")
        if supports_onlyoffice_viewer(meta.original_name, _content_type_base(meta)):
            await _sync_open_editor(
                di,
                file_id=payload.file_id,
                checksum=meta.checksum,
                file_size=meta.file_size,
                sync_options=payload,
            )
            meta = await _load_company_file(di, payload.file_id, scope.company_id)
    return OfficeFileEditorSyncResponse(
        file_id=meta.file_id, checksum=meta.checksum, file_size=meta.file_size
    )


async def op_editor_document_sync(
    payload: OfficeEditorSyncPayload,
    *,
    user: User,
    di: Di,
) -> OfficeDocumentEditorSessionResponse:
    _ = user
    scope = await namespace_scope(di)
    async with document_mutation_lock(di, payload.file_id):
        row = await load_binding(scope, payload.file_id, allow_deleted=True)
        await require_binding_catalog_access(di, row, scope.user_id)
        meta = await _load_company_file(di, row.file_id, scope.company_id)
        if supports_onlyoffice_viewer(meta.original_name, _content_type_base(meta)):
            await _sync_open_editor(
                di,
                file_id=row.file_id,
                checksum=meta.checksum,
                file_size=meta.file_size,
                sync_options=payload,
            )
    catalog_id = row.catalog_id
    if catalog_id is None:
        raise WsCommandError("not_found", "Binding not found", error_code="not_found")
    file_category, onlyoffice_document_type = resolve_binding_metadata(
        row.original_name,
        row.content_type.split(";", 1)[0].strip(),
    )
    return OfficeDocumentEditorSessionResponse(
        file_id=row.file_id,
        catalog_id=catalog_id,
        title=row.original_name,
        file_category=file_category,
        onlyoffice_document_type=onlyoffice_document_type,
        namespace=scope.namespace,
        editor_url=editor_embed_url(row.file_id, scope.namespace),
    )


async def op_document_share_resolve(
    payload: OfficeDocumentShareResolvePayload,
    *,
    user: User,
    di: Di,
) -> OfficeDocumentShareResolveResponse:
    """Метаданные документа по публичному токену ссылки; сам доступ даёт токен, не сессия."""
    _ = user
    try:
        target = await di.office_access_service.resolve_public_token(payload.token)
    except ValueError as exc:
        raise_not_found(exc)
    if target.kind != "binding" or target.binding is None:
        raise WsCommandError("not_found", "Link not found", error_code='not_found')
    row = target.binding
    if row.deleted_at is not None:
        raise WsCommandError("not_found", "Document not found", error_code='not_found')
    link = await DocumentLink.for_target("file", row.file_id)
    if link is None or not link.enabled:
        raise WsCommandError("not_found", "Link not found", error_code="not_found")
    if link.permission not in ("viewer", "editor"):
        raise WsCommandError(
            "ws_invalid_payload", f"Invalid link_permission: {link.permission}",
                  error_code='ws_invalid_payload',
              )
    file_category, onlyoffice_document_type = resolve_binding_metadata(
        row.original_name,
        row.content_type.split(";", 1)[0].strip(),
    )
    return OfficeDocumentShareResolveResponse(
        file_id=row.file_id,
        title=row.original_name,
        permission=link.permission,
        file_category=file_category,
        onlyoffice_document_type=onlyoffice_document_type,
    )
