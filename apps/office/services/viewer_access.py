"""Channel attachments remain subject to Files permissions for the lifetime of a preview."""

from core.authz.service import AuthzService
from core.files.create_spec import SYNC_SOURCE_KINDS
from core.files.models import FileRecord
from core.files.object_store.policy import principal_can_view_file
from core.files.object_store.principals import SessionPrincipal
from core.websocket import WsCommandError


async def require_attachment_access(
    record: FileRecord, viewer: SessionPrincipal | None, authz: AuthzService,
) -> None:
    if record.source_kind not in SYNC_SOURCE_KINDS:
        if viewer is not None:
            raise WsCommandError("forbidden", "Access denied", error_code="forbidden")
        return
    if (
        viewer is None
        or record.is_public or not record.company_id or record.deleted_at is not None
        or not await principal_can_view_file(record, viewer, authz)
    ):
        raise WsCommandError("forbidden", "Access denied", error_code="forbidden")
