#!/usr/bin/env python3
"""Files API: байты только chunked upload, upload-фабрика UI одна — `platform/file_create`.

Проверки: нет фабрик `<svc>/file_upload` и single-shot `POST .../api/v1/files/` в коде сервисов;
роутер Files API смонтирован в `create_service_app`; размещение `FileSourceKind`; запреты
base64-upload в Flow UI, A2A stream, почте, публичном поиске и markdown-редакторе.
"""

from __future__ import annotations

import re
import sys

from scripts.gates.kit import REPO_ROOT

# Фабрика upload сервиса вместо platform/file_create.
SERVICE_UPLOAD_FACTORY = re.compile(r"""name:\s*['\"][a-z_]+/file_upload['\"]""")

# Single-shot FormData POST на корень Files API (не /uploads, не /download, не domain routes).
SINGLE_SHOT_FILES_POST = re.compile(
    r"""(?:\.post\(\s*['\"]/(?:frontend|flows|networkle|sync|rag|worktracker|documents)/api/v1/files/['\"]"""
    r"""|path:\s*['\"]/(?:frontend|flows|networkle|sync|rag|worktracker|documents)/api/v1/files/['\"])"""
)


def _scan_upload_paths() -> list[str]:
    errors: list[str] = []
    for path in (REPO_ROOT / "apps").rglob("*"):
        if not path.is_file() or path.suffix not in {".js", ".ts"}:
            continue
        if {"node_modules", "ui-dist"} & set(path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = path.relative_to(REPO_ROOT)
        for match in SERVICE_UPLOAD_FACTORY.finditer(text):
            errors.append(f"{rel}: фабрика {match.group(0)} — upload только platform/file_create")
        if SINGLE_SHOT_FILES_POST.search(text):
            errors.append(f"{rel}: single-shot POST /api/v1/files/ forbidden (use /uploads)")
    return errors


def _check_files_router_mount() -> list[str]:
    errors: list[str] = []
    factory_path = REPO_ROOT / "core" / "app" / "factory.py"
    text = factory_path.read_text(encoding="utf-8")
    if "build_files_router" not in text:
        errors.append("core/app/factory.py: build_files_router must be mounted")
    if "files_api_prefix" not in text:
        errors.append("core/app/factory.py: files_api_prefix must mount Files API on each service")
    return errors


def _check_docs_placement_coverage() -> list[str]:
    """Every FileSourceKind must be auto-placement or explicit exempt."""
    from core.documents.paths import source_catalog_path
    from core.files.create_spec import FileSourceKind, FileSourceRef
    from core.files.registry import DOCS_PLACEMENT_EXEMPT_SOURCE_KINDS, PLACED_SOURCE_KINDS

    errors: list[str] = []
    for kind in FileSourceKind:
        exempt = kind in DOCS_PLACEMENT_EXEMPT_SOURCE_KINDS
        placed = kind in PLACED_SOURCE_KINDS
        if exempt == placed:
            errors.append(
                f"FileSourceKind.{kind.name} must be exactly one of exempt or placed"
            )
        if not placed:
            continue
        try:
            source_catalog_path(kind, FileSourceRef())
        except ValueError:
            continue
        except Exception as exc:
            errors.append(f"FileSourceKind.{kind.name} path builder failed closed: {exc}")
    return errors


FLOW_UI_ROOT = REPO_ROOT / "core" / "frontend" / "static" / "lib" / "flow-ui"

FLOW_UI_HOST = FLOW_UI_ROOT / "components" / "platform-flow-ui.ts"

FLOW_UI_SESSION_UPLOAD = FLOW_UI_ROOT / "runtime" / "session-file-upload.ts"


def _check_flow_ui_no_base64_upload() -> list[str]:
    """Flow UI upload: host делегирует uploadSessionFiles, который резолвит refs — не base64."""
    errors: list[str] = []
    for path in sorted(FLOW_UI_ROOT.rglob("*.ts")):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(REPO_ROOT)
        if "_fileToBase64Part" in text:
            errors.append(f"{rel}: _fileToBase64Part must be removed")
        if "readAsDataURL" in text:
            errors.append(f"{rel}: readAsDataURL file upload path forbidden")
    host_text = FLOW_UI_HOST.read_text(encoding="utf-8")
    if "uploadSessionFiles" not in host_text:
        errors.append("platform-flow-ui.ts: outbound files must delegate to uploadSessionFiles")
    upload_text = FLOW_UI_SESSION_UPLOAD.read_text(encoding="utf-8")
    if "resolvePlatformFileRefs" not in upload_text:
        errors.append("session-file-upload.ts: must use resolvePlatformFileRefs for outbound files")
    return errors


def _check_a2a_stream_url_only() -> list[str]:
    """Platform A2A builder accepts only url/file_id file parts."""
    errors: list[str] = []
    path = (
        REPO_ROOT
        / "core"
        / "frontend"
        / "static"
        / "lib"
        / "a2a"
        / "a2a-codec.ts"
)
    text = path.read_text(encoding="utf-8")
    if "typeof f.raw === 'string'" in text:
        errors.append("a2a-codec.ts: buildA2aFileParts must not accept f.raw")
    if "fw.bytes" in text:
        errors.append("a2a-codec.ts: buildA2aFileParts must not accept file.bytes")
    if "f.data != null" in text or "f && f.data" in text:
        errors.append("a2a-codec.ts: buildA2aFileParts must not accept f.data fallback")
    if "file part requires url" not in text:
        errors.append("a2a-codec.ts: buildA2aFileParts must require url for file parts")
    return errors


def _check_mail_no_content_base64() -> list[str]:
    """Mail public attachment and modal: file_id only, no content_base64."""
    errors: list[str] = []
    models_dir = REPO_ROOT / "core" / "mail" / "models"
    models_text = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(models_dir.glob("*.py"))
    )
    if "content_base64" in models_text:
        errors.append("core/mail/models: content_base64 must be removed")
    if "attachment.file_id required" not in models_text:
        errors.append("core/mail/models: MailSendPayload must require attachment.file_id")
    modal = (
        REPO_ROOT
        / "core"
        / "frontend"
        / "static"
        / "lib"
        / "components"
        / "platform-mail-modal.ts"
)
    modal_text = modal.read_text(encoding="utf-8")
    if "content_base64" in modal_text:
        errors.append("platform-mail-modal.ts: content_base64 download path forbidden")
    if "atob(" in modal_text:
        errors.append("platform-mail-modal.ts: atob attachment download forbidden")
    service = REPO_ROOT / "core" / "mail" / "service.py"
    service_text = service.read_text(encoding="utf-8")
    if "to_public_inbound" in service_text:
        errors.append("core/mail/service.py: to_public_inbound must be removed")
    if "include_attachment_content" in service_text:
        errors.append("core/mail/service.py: include_attachment_content must be removed")
    return errors


def _check_public_search_no_base64_upload() -> list[str]:
    """Public search: browser files → chunked upload + Part.url, not base64."""
    errors: list[str] = []
    path = (
        REPO_ROOT
        / "apps"
        / "frontend"
        / "ui"
        / "_helpers"
        / "public-search-files.ts"
)
    text = path.read_text(encoding="utf-8")
    if "readAsDataURL" in text:
        errors.append("public-search-files.ts: readAsDataURL forbidden")
    if "fileToPublicSearchA2aPart" in text or "filesToPublicSearchA2aParts" in text:
        errors.append("public-search-files.ts: base64 A2A part helpers must be removed")
    if "uploadPlatformFile" not in text:
        errors.append("public-search-files.ts: must use uploadPlatformFile")
    if "uploadPublicSearchFilesForA2a" not in text:
        errors.append("public-search-files.ts: uploadPublicSearchFilesForA2a required")
    resource = (
        REPO_ROOT
        / "apps"
        / "frontend"
        / "ui"
        / "events"
        / "resources"
        / "public-search.resource.ts"
)
    resource_text = resource.read_text(encoding="utf-8")
    if "uploadPublicSearchFilesForA2a" not in resource_text:
        errors.append("public-search.resource.ts: must call uploadPublicSearchFilesForA2a")
    if "item.data" in resource_text and "files[" in resource_text:
        errors.append("public-search.resource.ts: base64 files[n].data payload forbidden")
    return errors


def _check_markdown_editor_no_base64_attach() -> list[str]:
    """Mail compose attachments: chunked upload + file_id, not btoa(arrayBuffer)."""
    errors: list[str] = []
    path = (
        REPO_ROOT
        / "core"
        / "frontend"
        / "static"
        / "lib"
        / "components"
        / "platform-markdown-editor.ts"
)
    text = path.read_text(encoding="utf-8")
    if "content_base64" in text:
        errors.append("platform-markdown-editor.ts: content_base64 attach forbidden")
    if "btoa(" in text:
        errors.append("platform-markdown-editor.ts: btoa file attach forbidden")
    if "arrayBuffer()" in text:
        errors.append("platform-markdown-editor.ts: arrayBuffer file attach forbidden")
    if "uploadPlatformFile" not in text:
        errors.append("platform-markdown-editor.ts: must use uploadPlatformFile")
    reducer = (
        REPO_ROOT
        / "core"
        / "frontend"
        / "static"
        / "lib"
        / "events"
        / "reducers"
        / "mail.ts"
)
    reducer_text = reducer.read_text(encoding="utf-8")
    if "content_base64 required" in reducer_text:
        errors.append("mail.ts reducer: content_base64 compose path must be removed")
    if "attachment.file_id required" not in reducer_text:
        errors.append("mail.ts reducer: attachment.file_id required")
    return errors


def _check_chunked_only_upload() -> list[str]:
    """No single-shot FormData POST /files/ and no single_shot_max_bytes."""
    errors: list[str] = []
    api_path = REPO_ROOT / "core" / "files" / "api.py"
    api_text = api_path.read_text(encoding="utf-8")
    if 'router.add_api_route("/",' in api_text or 'add_api_route("/", upload' in api_text:
        errors.append("core/files/api.py: POST / single-shot upload must be removed")
    if "UploadFile" in api_text or "single_shot" in api_text:
        errors.append("core/files/api.py: UploadFile/single_shot must be removed")

    config_path = REPO_ROOT / "core" / "config" / "models.py"
    if "single_shot_max_bytes" in config_path.read_text(encoding="utf-8"):
        errors.append("core/config/models.py: single_shot_max_bytes must be removed")

    files_url_js = (
        REPO_ROOT
        / "core"
        / "frontend"
        / "static"
        / "lib"
        / "utils"
        / "platform-files-url.ts"
)
    if not files_url_js.is_file():
        errors.append("platform-files-url.ts must exist")
    else:
        files_url_text = files_url_js.read_text(encoding="utf-8")
        if "resolvePlatformFilesApiBase" not in files_url_text:
            errors.append("platform-files-url.ts: resolvePlatformFilesApiBase required")
        if "setPlatformFilesRouteSegment" not in files_url_text:
            errors.append("platform-files-url.ts: setPlatformFilesRouteSegment required")

    app_js = (
        REPO_ROOT
        / "core"
        / "frontend"
        / "static"
        / "lib"
        / "base"
        / "PlatformApp.ts"
)
    if "setPlatformFilesRouteSegment" not in app_js.read_text(encoding="utf-8"):
        errors.append("PlatformApp.ts: must bind files route segment via setPlatformFilesRouteSegment")

    upload_js = (
        REPO_ROOT
        / "core"
        / "frontend"
        / "static"
        / "lib"
        / "utils"
        / "platform-file-upload.ts"
)
    upload_text = upload_js.read_text(encoding="utf-8")
    if "_uploadSingleShot" in upload_text or "singleShotMaxBytes" in upload_text:
        errors.append("platform-file-upload.ts: single-shot branch must be removed")
    if "FormData" in upload_text:
        errors.append("platform-file-upload.ts: FormData upload forbidden")
    if "const FILES_BASE = '/frontend/api/v1/files'" in upload_text:
        errors.append("platform-file-upload.ts: hardcoded frontend FILES_BASE forbidden")
    if "resolvePlatformFilesApiBase" not in upload_text:
        errors.append("platform-file-upload.ts: must use resolvePlatformFilesApiBase")

    multipart_path = (
        REPO_ROOT
        / "core"
        / "frontend"
        / "static"
        / "lib"
        / "events"
        / "factories"
        / "_multipart-upload.ts"
)
    if multipart_path.is_file():
        errors.append("_multipart-upload.ts must be deleted")

    events_index = (
        REPO_ROOT / "core" / "frontend" / "static" / "lib" / "events" / "index.ts"
)
    if "createMultipartFileUploadOp" in events_index.read_text(encoding="utf-8"):
        errors.append("events/index.ts: createMultipartFileUploadOp export must be removed")

    forbidden_formdata_posts = (
        (
            REPO_ROOT
            / "core"
            / "frontend"
            / "static"
            / "lib"
            / "events"
            / "resources"
            / "rag-documents.resource.ts",
            "/frontend/api/v1/files/",
),
        (
            REPO_ROOT
            / "apps"
            / "office"
            / "ui"
            / "events"
            / "resources"
            / "documents.resource.ts",
            "FormData",
        ),
        (
            REPO_ROOT
            / "apps"
            / "networkle"
            / "ui"
            / "events"
            / "resources"
            / "attachments.resource.ts",
            "FormData",
        ),
        (
            REPO_ROOT
            / "core"
            / "frontend"
            / "static"
            / "lib"
            / "events"
            / "effects"
            / "files.effect.ts",
            "FormData",
        ),
    )
    for path, needle in forbidden_formdata_posts:
        text = path.read_text(encoding="utf-8")
        if needle in text:
            errors.append(f"{path.relative_to(REPO_ROOT)}: forbidden `{needle}` in upload path")
    return errors


def main() -> int:
    errors = _scan_upload_paths()
    errors.extend(_check_files_router_mount())
    errors.extend(_check_docs_placement_coverage())
    errors.extend(_check_flow_ui_no_base64_upload())
    errors.extend(_check_a2a_stream_url_only())
    errors.extend(_check_mail_no_content_base64())
    errors.extend(_check_public_search_no_base64_upload())
    errors.extend(_check_markdown_editor_no_base64_attach())
    errors.extend(_check_chunked_only_upload())
    if errors:
        print("check_files_canon: FAIL", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("check_files_canon: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
