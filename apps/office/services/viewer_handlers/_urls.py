"""URL helpers для viewer handlers."""

from __future__ import annotations

from urllib.parse import quote

from apps.office.services.onlyoffice_jwt import encode_download_token
from apps.office.services.viewer_context import ViewerOpenContext
from core.documents.viewer.jwt import encode_viewer_save_token, encode_viewer_stream_token
from core.documents.viewer.models import DocumentViewerHandlerId, OfficeViewerScope
from core.files.object_store.principals import SessionPrincipal


def office_content_disposition(original_name: str, *, disposition: str = "inline") -> str:
    """RFC 6266 Content-Disposition: ASCII-имя + UTF-8 filename* (кириллица и т.п.)."""
    name = (original_name or "document").replace("\r", "").replace("\n", "")[:800]
    ascii_name = name.encode("ascii", "ignore").decode("ascii").strip() or "document"
    ascii_name = ascii_name.replace("\\", "_").replace('"', "'")[:200]
    encoded = quote(name, safe="")
    return f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded}"


def office_signed_download_url(
    *,
    base_url: str,
    file_id: str,
    company_id: str,
    viewer_scope: OfficeViewerScope,
    secret: str,
    ttl_seconds: int,
    checksum: str | None = None,
    viewer: SessionPrincipal | None = None,
) -> str:
    download_token = encode_download_token(
        checksum=checksum,
        file_id=file_id,
        viewer=viewer,
        company_id=company_id,
        viewer_scope=viewer_scope,
        secret=secret,
        ttl_seconds=ttl_seconds,
    )
    return f"{base_url.rstrip('/')}/documents/api/v1/office-download?token={quote(download_token, safe='')}"


def download_url_for_context(ctx: ViewerOpenContext) -> str | None:
    return office_signed_download_url(
        base_url=ctx.browser_public_base_url,
        viewer=ctx.viewer,
        file_id=ctx.file_record.file_id,
        company_id=ctx.company_id,
        viewer_scope=ctx.viewer_scope,
        secret=ctx.jwt_secret,
        ttl_seconds=ctx.download_token_ttl_seconds,
    )


def viewer_stream_url(
    *,
    base_url: str,
    handler: DocumentViewerHandlerId,
    viewer_scope: OfficeViewerScope,
    file_id: str,
    company_id: str,
    content_type: str,
    secret: str,
    ttl_seconds: int,
    edit_mode: bool = False,
    public_link_token_hash: str | None = None,
    viewer: SessionPrincipal | None = None,
) -> str:
    token = encode_viewer_stream_token(
        handler=handler,
        viewer_scope=viewer_scope,
        file_id=file_id,
        viewer=viewer,
        company_id=company_id,
        content_type=content_type,
        secret=secret,
        ttl_seconds=ttl_seconds,
        edit_mode=edit_mode,
        public_link_token_hash=public_link_token_hash,
    )
    return f"{base_url.rstrip('/')}/documents/api/v1/viewer-stream?token={quote(token, safe='')}"


def stream_url_for_context(ctx: ViewerOpenContext, content_type: str, *, edit_mode: bool = False) -> str:
    return viewer_stream_url(
        base_url=ctx.browser_public_base_url,
        handler=ctx.handler_id,
        viewer_scope=ctx.viewer_scope,
        file_id=ctx.file_record.file_id,
        company_id=ctx.company_id,
        viewer=ctx.viewer,
        content_type=content_type,
        secret=ctx.jwt_secret,
        ttl_seconds=ctx.download_token_ttl_seconds,
        edit_mode=edit_mode,
        public_link_token_hash=ctx.public_link_token_hash,
    )


def viewer_save_url(
    *,
    base_url: str,
    viewer_scope: OfficeViewerScope,
    file_id: str,
    company_id: str,
    secret: str,
    ttl_seconds: int,
    public_link_token_hash: str | None = None,
) -> str:
    token = encode_viewer_save_token(
        viewer_scope=viewer_scope,
        file_id=file_id,
        company_id=company_id,
        secret=secret,
        ttl_seconds=ttl_seconds,
        public_link_token_hash=public_link_token_hash,
    )
    return f"{base_url.rstrip('/')}/documents/api/v1/viewer-save?token={quote(token, safe='')}"
