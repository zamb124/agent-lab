"""Tenant-resolver файлов sync: вложения канала живут в tenant канала (sync.mdc).

Кросс-компанейский участник загружает файл в чужой канал — FileRecord
получает company_id tenant-владельца канала, а не активной компании
загружающего. Чтение всегда parent-first через FGA (files.mdc).
"""

from __future__ import annotations

from apps.sync.services.channel_scope import require_channel_scope
from core.authz.service import AuthzService
from core.context import require_context
from core.files.chunked_upload import FileTenantResolver
from core.files.create_spec import SYNC_SOURCE_KINDS, FileSourceKind, FileSourceRef


def sync_file_tenant_resolver(authz: AuthzService) -> FileTenantResolver:
    """Замыкает резолвер: tenant файла — компания канала из source_ref.

    Upload в канал — объектная операция: членство по FGA обязательно ещё
    до создания upload-сессии, иначе посторонний сажает файлы в чужой tenant.
    """

    async def resolve(kind: FileSourceKind, ref: FileSourceRef) -> str | None:
        if kind not in SYNC_SOURCE_KINDS:
            return None
        channel_id = ref.channel_id
        if channel_id is None or channel_id == "":
            return None
        user_id = require_context().user.user_id
        scope = await require_channel_scope(channel_id, user_id=user_id, authz=authz)
        return scope.tenant_company_id

    return resolve
