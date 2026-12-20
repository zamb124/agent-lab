"""
Публичный сайт: анонимный доступ по ссылке.

Единственная часть API без namespace в запросе: посетитель по ссылке его не
знает. Пространство берётся из страницы, найденной по хешу токена, и дальше
используется как граница для всего остального.

Токен живёт на корне сайта, а сам сайт — опубликованное поддерево этого корня:
подстраницы открываются по той же ссылке, а снятая с публикации страница
скрывает и всех своих потомков. `WikiLinkPermission` — `viewer` или `editor`;
"""

from __future__ import annotations

from botocore.exceptions import ClientError
from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse

from apps.wiki.content.markdown_serializer import document_to_markdown
from apps.wiki.content.public_media import rewrite_cover_for_public, rewrite_media_for_public
from apps.wiki.di import Di
from apps.wiki.models.api import (
    WikiPublicPageResponse,
    WikiPublicPageSummary,
    WikiPublicTreeResponse,
)
from apps.wiki.models.page import WikiPage
from core.clients.wiki_models import WikiMarkdownResponse
from core.errors.boundary import PlatformNotFoundError
from core.files.http_range import RangeNotSatisfiableError
from core.files.object_store.gate import FileGate
from core.files.object_store.principals import SystemPrincipal
from core.files.streaming import stream_file_handle
from core.logging import get_logger
from core.websocket import WsCommandError

logger = get_logger(__name__)

router = APIRouter(prefix="/public", tags=["wiki-public"])


def _public_page_response(page: WikiPage, link_token: str) -> WikiPublicPageResponse:
    return WikiPublicPageResponse(
        wiki_page_id=page.wiki_page_id,
        parent_page_id=page.parent_page_id,
        title=page.title,
        icon=page.icon,
        cover_url=rewrite_cover_for_public(page.cover_url, link_token),
        is_full_width=page.is_full_width,
        content=rewrite_media_for_public(page.content, link_token),
        updated_at=page.updated_at,
    )


@router.get("/pages/{link_token}", response_model=WikiPublicPageResponse)
async def get_public_page(di: Di, link_token: str) -> WikiPublicPageResponse:
    _ = di
    page = await WikiPage.find_published_link(link_token)
    if page is None:
        raise WsCommandError("not_found", "Page not found", error_code="not_found")
    return _public_page_response(page, link_token)


@router.get("/pages/{link_token}/markdown", response_model=WikiMarkdownResponse)
async def get_public_page_markdown(
    di: Di, link_token: str
) -> WikiMarkdownResponse:
    _ = di
    page = await WikiPage.find_published_link(link_token)
    if page is None:
        raise WsCommandError("not_found", "Page not found", error_code="not_found")
    return WikiMarkdownResponse(
        wiki_page_id=page.wiki_page_id,
        updated_at=page.updated_at,
        title=page.title,
        markdown=document_to_markdown(rewrite_media_for_public(page.content, link_token)),
    )


@router.get("/pages/{link_token}/tree", response_model=WikiPublicTreeResponse)
async def get_public_site_tree(di: Di, link_token: str) -> WikiPublicTreeResponse:
    items = await di.wiki_service.get_public_site_tree(link_token)
    if not items:
        raise WsCommandError("not_found", "Page not found", error_code="not_found")
    return WikiPublicTreeResponse(
        root_page_id=items[0].wiki_page_id,
        items=[
            WikiPublicPageSummary(
                wiki_page_id=item.wiki_page_id,
                parent_page_id=item.parent_page_id,
                title=item.title,
                icon=item.icon,
                has_children=item.has_children,
            )
            for item in items
        ],
    )


@router.get("/pages/{link_token}/pages/{wiki_page_id}", response_model=WikiPublicPageResponse)
async def get_public_site_page(
    di: Di, link_token: str, wiki_page_id: str
) -> WikiPublicPageResponse:
    page = await di.wiki_service.get_public_site_page(link_token, wiki_page_id)
    if page is None:
        raise WsCommandError("not_found", "Page not found", error_code="not_found")
    return _public_page_response(page, link_token)


@router.get(
    "/pages/{link_token}/pages/{wiki_page_id}/markdown", response_model=WikiMarkdownResponse
)
async def get_public_site_page_markdown(
    di: Di, link_token: str, wiki_page_id: str
) -> WikiMarkdownResponse:
    page = await di.wiki_service.get_public_site_page(link_token, wiki_page_id)
    if page is None:
        raise WsCommandError("not_found", "Page not found", error_code="not_found")
    return WikiMarkdownResponse(
        wiki_page_id=page.wiki_page_id,
        updated_at=page.updated_at,
        title=page.title,
        markdown=document_to_markdown(rewrite_media_for_public(page.content, link_token)),
    )


@router.get("/pages/{link_token}/files/{file_id}", response_model=None)
async def get_public_site_file(
    di: Di, link_token: str, file_id: str, request: Request, v: str | None = None
) -> StreamingResponse | Response:
    """Файл публичного сайта.

    Права проверяет содержимое: файл отдаётся только если он встречается на
    опубликованной странице этого сайта. Отдаём лишь то, что лежит в S3 —
    внешние хранилища через публичную ссылку не проксируем.
    """
    file_record = await di.wiki_service.public_file(link_token, file_id)
    if file_record is None or not file_record.company_id:
        raise WsCommandError("not_found", "File not found", error_code="not_found")
    if file_record.storage_id == "" or file_record.s3_key == "":
        raise WsCommandError("not_found", "File not found", error_code="not_found")
    if file_record.content_type == "":
        raise WsCommandError("internal", "File has no content_type", error_code="internal")

    handle = await FileGate().open_record(
        file_record,
        SystemPrincipal(company_id=file_record.company_id),
    )
    content_type = file_record.content_type
    if v is not None:
        if v.strip() == "":
            raise WsCommandError("invalid", "Empty image variant", error_code="invalid")
        try:
            resolved_variant = await di.image_variant_service.ensure_variant_key(
                file_record, v
            )
        except PlatformNotFoundError as exc:
            raise WsCommandError("not_found", "File not found", error_code="not_found") from exc
        handle = handle.with_key(resolved_variant.key)
        content_type = resolved_variant.content_type
    range_raw = request.headers.get("range")
    try:
        response = await stream_file_handle(
            handle=handle,
            content_type=content_type,
            range_header=range_raw.strip() if isinstance(range_raw, str) else None,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    except RangeNotSatisfiableError as exc:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{exc.total_size}"})
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        status = exc.response["ResponseMetadata"]["HTTPStatusCode"]
        if code in ("404", "NoSuchKey", "NotFound") or status == 404:
            raise WsCommandError("not_found", "File not found", error_code="not_found") from exc
        logger.exception("wiki.public_file_download_failed", file_id=file_id)
        raise WsCommandError("upstream", "Failed to read file", error_code="upstream") from exc
