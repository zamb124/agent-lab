"""Операции платформы для SDK через API сервиса."""
from __future__ import annotations

import asyncio
import base64
import fnmatch
import json
import re
import uuid
from collections.abc import AsyncIterator
from hashlib import sha256

from fastapi import HTTPException
from pydantic import BaseModel

from core.ai.router_flow import ProxyTurn
from core.ai.runtime import LLMRuntime, synthesize_speech_audio, transcribe_audio_bytes
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.billing.service import COST_ORIGIN_PLATFORM
from core.billing.speech_usage import record_stt_usage_span, record_tts_usage_span
from core.capabilities import (
    CapabilityCallRequest,
    verify_execution_context,
)
from core.capabilities.cancellation import TaskCancellation
from core.capabilities.operations import (
    CapabilityHandler,
    Operations,
    optional_string,
    required_string,
)
from core.capabilities.tables_capabilities import (
    TABLES,
    TablesCreateArgs,
)
from core.clients.documents_client import DocumentsClient
from core.clients.image_gen import (
    ImageGenClient,
    ImageGenReference,
    ImageGenSpec,
    ImagesEditArgs,
    ImagesGenerateArgs,
    require_image_gen_enabled,
)
from core.clients.redis_client import RedisClient
from core.config.models import ImageGenConfig
from core.context import require_active_company
from core.context.capability import capability_context
from core.data_tables.service import DataTableService
from core.errors.boundary import PlatformAccessDeniedError, PlatformNotFoundError
from core.files.audio_probe import probe_audio_duration_seconds_from_upload
from core.files.comparison import (
    CompareFilesArgs,
    ComparisonAnalysis,
    FileComparisonResult,
    compare_markdown,
    comparison_changes,
    section_moves,
)
from core.files.create_spec import (
    FileCreateSpec,
    FilePostCreate,
    FileSourceKind,
    FileSourceRef,
)
from core.files.docx_template import DocxTemplater
from core.files.file_ref import FileRef, stored_file_ref
from core.files.image_region import (
    LocateImageRegionsArgs,
    MaterializeImageRegionsArgs,
    locate_image_regions,
    materialize_image_regions,
    persist_page_reference,
    photo_source_ids,
)
from core.files.markdown import markdown_parser, markdown_part
from core.files.models import FileRecord
from core.files.object_store.gate import FileGate
from core.files.object_store.policy import (
    authorize_file,
    authorize_file_mutation,
    principal_can_view_file,
)
from core.files.object_store.principals import ExecutionPrincipal
from core.files.operations import (
    MAX_FILE_PARTS,
    CatalogPart,
    CreateFileArgs,
    DeleteFileArgs,
    DocumentPart,
    EditFileArgs,
    FilePart,
    FillTemplateRequest,
    GlobFilesArgs,
    GrepFilesArgs,
    ListFilesArgs,
    MarkdownSearch,
    MarkdownSource,
    ReplaceFileArgs,
    materialize_member,
    read_selection,
)
from core.files.reader import FileReader, FileReadError
from core.files.reader.archive import ArchiveBudget
from core.files.reader.engine import failed_file_result, read_files_to_envelope, resolve_selection
from core.files.reader.markdown import file_uri, selection_from_uri
from core.files.reader.models import (
    ReadFileArgs,
    ReadFileEnvelope,
    ReadFileInput,
    RecognitionOptions,
)
from core.files.reader.service import read_stored_file_by_id
from core.files.registry import default_retention_for_source
from core.files.retention import FileRetentionKind, FileRetentionSpec
from core.files.selection import FileSelection
from core.files.service import FilesService, GeneratedContent
from core.files.writer import ContentMode, FileWriteError, FileWriter, WriteOptions
from core.files.writer.md_parse import image_source, image_tokens
from core.files.writer.service import DOCUMENT_IMAGE_TYPES
from core.models.flow_speech_settings import FlowSpeechSettings
from core.text_transforms import TextTransformService
from core.types import (
    JsonArray,
    JsonObject,
    require_json_object,
)
from core.viz import VIZ_MAX_BYTES, VizDocument, parse_viz_document_bytes


class _ReadPosition(BaseModel):
    selection: FileSelection
    args: ReadFileArgs
    remaining_archive_bytes: int | None = None


def _position_key(request: CapabilityCallRequest, cursor: str) -> str:
    context = request.context
    scope = json.dumps(
        [context.company_id, context.user_id, context.flow_id, context.session_id, cursor]
    )
    return "files:read:" + sha256(scope.encode()).hexdigest()



def _execution_speech(request: CapabilityCallRequest, selected: FlowSpeechSettings) -> FlowSpeechSettings:
    profile = verify_execution_context(request.context).speech
    return profile.overlay(selected) if profile else selected


def _glob_literal(pattern: str) -> str:
    if "[" in pattern:
        return ""
    best = ""
    current: list[str] = []
    for char in pattern:
        if char in "*?":
            if len(current) > len(best):
                best = "".join(current)
            current = []
            continue
        current.append(char)
    if len(current) > len(best):
        best = "".join(current)
    return best


def _session_output_spec(
    request: CapabilityCallRequest, *, inputs: tuple[FileSelection, ...] = (), delivery_id: str | None = None
) -> FileCreateSpec:
    """Generated documents belong to the originating session. Keep durable output permanent."""
    return FileCreateSpec(
        source_kind=FileSourceKind.FLOW_SESSION,
        source_ref=FileSourceRef(
            flow_id=request.context.flow_id, session_id=request.context.session_id, delivery_id=delivery_id,
        ),
        retention=FileRetentionSpec(kind=FileRetentionKind.PERMANENT),
        metadata={
            "inputs": [
                require_json_object(item.model_dump(mode="json"), "source") for item in inputs
            ]
        } if inputs else None,
    )



class DocumentOperations(Operations):
    def __init__(
        self,
        *,
        documents_client: DocumentsClient,
        data_table_service: DataTableService,
        files_service: FilesService,
        text_transform_service: TextTransformService,
        authz_service: AuthzService,
        redis_client: RedisClient,
        llm_runtime: LLMRuntime,
        image_gen: ImageGenConfig,
    ) -> None:
        self._documents_client: DocumentsClient = documents_client
        self._data_table_service: DataTableService = data_table_service
        self._files_service: FilesService = files_service
        self._text_transform_service: TextTransformService = text_transform_service
        self._authz_service: AuthzService = authz_service
        super().__init__(redis_client)
        self._llm_runtime: LLMRuntime = llm_runtime
        self._image_gen: ImageGenConfig = image_gen
        self._handlers: dict[str, CapabilityHandler] = {
            "files.create": self._files_create,
            "files.replace": self._files_replace,
            "files.edit": self._files_edit,
            "files.delete": self._files_delete,
            "files.list": self._files_list,
            "files.glob": self._files_glob,
            "files.grep": self._files_grep,
            "files.compare": self._files_compare,
            "files.read_viz": self._read_viz,
            "files.write_viz": self._write_viz,
            "files.get_bytes": self._files_get_bytes,
            "files.get_metadata": self._files_get_metadata,
            "files.read": self._files_read,
            "files.locate_image_regions": self._files_locate_image_regions,
            "files.materialize_image_regions": self._files_materialize_image_regions,
            "images.generate": self._images_generate,
            "images.edit": self._images_edit,
            "files.fill_docx_template": self._files_fill_docx_template,
            "tables.create_for_flow": self._tables_create_for_flow,
            "voice.transcribe_audio": self._voice_transcribe_audio,
            "voice.synthesize_speech": self._voice_synthesize_speech,
        }
        TABLES.bind(self._handlers, self._data_table_service)

    async def _tables_create_for_flow(self, request: CapabilityCallRequest) -> JsonObject:
        async with capability_context(request.context):
            args = TablesCreateArgs.model_validate(request.kwargs)
            record = await args.create(self._data_table_service)
            schema = await self._data_table_service.get_schema(record.file_id)
            return {"file": stored_file_ref(record).to_json_object(), "schema": schema.model_dump(mode="json")}

    def _execution_file_principal(self, request: CapabilityCallRequest) -> ExecutionPrincipal:
        return ExecutionPrincipal(
            public_embed_session_id=request.context.public_embed_session_id,
            session_id=request.context.session_id,
            company_id=request.context.company_id,
            flow_id=request.context.flow_id,
            user_id=request.context.user_id,
        )

    async def _require_authorized_file(
        self,
        request: CapabilityCallRequest,
        file_id: str,
    ) -> FileRecord:
        record = await FileRecord.get(file_id)
        if record is None:
            user_id = request.context.user_id
            if (
                user_id is not None
                and user_id.strip() != ""
                and not user_id.strip().startswith("flow-ui-share-")
            ):
                await self._authz_service.require_can_view(
                    AuthzObject.company(request.context.company_id),
                    user_id=user_id.strip(),
                )
            raise PlatformNotFoundError(f"File not found: {file_id}")
        await authorize_file(
            record,
            self._execution_file_principal(request),
            self._authz_service,
        )
        return record

    async def _file_media(
        self, request: CapabilityCallRequest, content: str, mode: ContentMode, options: WriteOptions,
        *, inputs: list[FileSelection] | None = None,
    ) -> dict[str, tuple[bytes, str]]:
        media: dict[str, tuple[bytes, str]] = {}
        if mode in ("raw", "base64") or "!" not in content:
            return media
        total = 0
        limits = ArchiveBudget()
        for token in image_tokens(markdown_parser().parse(content)):
            uri = image_source(token)
            if uri in media:
                continue
            selection = selection_from_uri(uri)
            record = await self._require_authorized_file(request, selection.file_id)
            if selection.checksum is not None and selection.checksum != record.checksum:
                raise ValueError("Image version changed")
            if inputs is not None:
                pinned = selection.model_copy(update={"checksum": record.checksum})
                if pinned not in inputs:
                    inputs.append(pinned)
            if selection.path:
                child, raw = await resolve_selection(
                    FileReader(), stored_file_ref(record), selection, limits
                )
                if raw is None or len(raw) > options.max_image_bytes:
                    raise ValueError("Image size limit exceeded")
                total += len(raw)
                if total > 64 * 1024 * 1024:
                    raise ValueError("Image size limit exceeded")
                if child.content_type not in DOCUMENT_IMAGE_TYPES:
                    raise ValueError("Unsupported image MIME type")
                media[uri] = (raw, child.content_type)
                continue
            total += record.file_size
            if (
                record.file_size > options.max_image_bytes
                or total > 64 * 1024 * 1024
            ):
                raise ValueError("Image size limit exceeded")
            if record.content_type not in DOCUMENT_IMAGE_TYPES:
                raise ValueError("Unsupported image MIME type")
            handle = await FileGate(self._authz_service).open_record(
                record, self._execution_file_principal(request)
            )
            media[uri] = (await handle.read_bytes(), record.content_type)
        return media

    async def _resolve_parts(
        self, request: CapabilityCallRequest, selection: list[FilePart]
    ) -> list[str | DocumentPart]:
        parts: list[str | DocumentPart] = []
        for part in selection:
            if not isinstance(part, CatalogPart):
                parts.append(part)
            else:
                matches: list[tuple[str, str, DocumentPart]] = []
                async for record in self._iter_visible_files(
                    request, name_query=_glob_literal(part.glob), catalog_id=part.catalog_id
                ):
                    if not fnmatch.fnmatchcase(record.original_name, part.glob):
                        continue
                    if len(parts) + len(matches) >= MAX_FILE_PARTS:
                        raise ValueError(f"Select at most {MAX_FILE_PARTS} parts")
                    matches.append(
                        (
                            record.original_name.casefold(),
                            record.file_id,
                            DocumentPart(file_id=record.file_id, checksum=record.checksum),
                        )
                    )
                if not matches:
                    raise ValueError("No matching files in the selected catalog")
                parts.extend(ref for _, _, ref in sorted(matches, key=lambda row: row[:2]))
            if len(parts) > MAX_FILE_PARTS:
                raise ValueError(f"Select at most {MAX_FILE_PARTS} parts")
        return parts

    def _session_writer(
        self,
        request: CapabilityCallRequest,
        inputs: tuple[FileSelection, ...],
        *,
        delivery_id: str | None = None,
        options: WriteOptions | None = None,
        media: dict[str, tuple[bytes, str]] | None = None,
    ) -> FileWriter:
        """Recheck permissions and pinned versions after conversion, before persisting any bytes."""
        async def verify_sources() -> None:
            claims = verify_execution_context(request.context)
            await TaskCancellation(claims.company_id, claims.task_id, self._redis_client).check(user_id=claims.user_id)
            verified: set[tuple[str, str]] = set()
            for ref in inputs:
                if not ref.checksum:
                    raise FileReadError("Source version unavailable")
                key = (ref.file_id, ref.checksum)
                if key in verified:
                    continue
                latest = await self._require_authorized_file(request, ref.file_id)
                if latest.deleted_at is not None:
                    raise PlatformNotFoundError("Source no longer available")
                if latest.checksum != ref.checksum:
                    raise FileReadError("Source changed during assembly")
                verified.add(key)

        return FileWriter(
            files_service=self._files_service,
            default_spec=_session_output_spec(request, inputs=inputs, delivery_id=delivery_id),
            options=options,
            media=media,
            before_upload=verify_sources,
        )

    async def _files_create(
        self, request: CapabilityCallRequest, *, sources: tuple[FileSelection, ...] = ()
    ) -> JsonObject:
        inputs = list(sources)
        args = CreateFileArgs.model_validate(request.kwargs)
        content_value: str | bytes | GeneratedContent | None = args.content
        if args.source is not None:
            async with capability_context(request.context):
                root = await self._require_authorized_file(request, args.source.file_id)
                inputs.append(args.source)
                replacement = None
                if args.replace_with is not None:
                    record = await self._require_authorized_file(request, args.replace_with.file_id)
                    replacement = (stored_file_ref(record), args.replace_with)
                    inputs.append(args.replace_with)
                if args.source.path:
                    content_value = await materialize_member(
                        stored_file_ref(root), args.source, args.original_name, replacement
                    )
                else:
                    version = args.source.checksum
                    if not version or root.checksum != version or not root.original_name.lower().endswith(".docx"):
                        raise FileReadError("Native PDF conversion requires the current DOCX version")

                    async def render_pdf() -> bytes:
                        return await self._documents_client.render_pdf(root.file_id, checksum=version)

                    content_value = GeneratedContent(f"pdf:{root.file_id}:{version}", render_pdf)
        if args.search is not None:
            report = await self._search_files(request, args.search, export=True)
            if not report.result.complete:
                raise FileReadError("Incomplete search. Review skipped sources with grep_files.")
            inputs.extend(report.sources)
            if args.original_name.lower().endswith(".xlsx"):
                content_value = await asyncio.to_thread(
                    FileWriter.build_spreadsheet, report.result.spreadsheet_rows(args.search.output)
                )
            else:
                content_value = report.result.model_dump_json()
        parts = args.parts
        if parts is not None:
            chunks: list[str] = []
            anchors: set[str] = set()
            async with capability_context(request.context):
                for part in await self._resolve_parts(request, parts):
                    if isinstance(part, str):
                        chunks.append(await asyncio.to_thread(markdown_part, part, anchors))
                    else:
                        source = await self._selected_source(
                            request, part, embed_images=True, recognition=args.recognition
                        )
                        if source.warnings:
                            raise FileReadError("Incomplete input: " + " ".join(source.warnings))
                        chunks.append(
                            await asyncio.to_thread(markdown_part, source.editable_text(), anchors, section=part.section)
                        )
                        inputs.append(source.ref)
            content_value = "\n\n".join(chunks)
        if content_value is None or (isinstance(content_value, str) and not content_value.strip()):
            raise TypeError("content must be non-empty")
        content = content_value
        original_name = required_string(args.original_name, "original_name")
        content_mode: ContentMode = (
            "raw" if args.search or args.source else "markdown" if parts is not None else args.content_mode
        )
        async with capability_context(request.context):
            options = WriteOptions.model_validate(args, from_attributes=True)
            media = (
                await self._file_media(request, content, content_mode, options, inputs=inputs)
                if isinstance(content, str) else {}
            )
            delivery_id = f"create:{args.delivery_id}" if args.delivery_id else None
            writer = self._session_writer(
                request, tuple(inputs), delivery_id=delivery_id, options=options, media=media,
            )
            warnings: list[str] = []
            try:
                record = await writer.write(
                    content=content,
                    original_name=original_name,
                    content_mode=content_mode,
                    public=False,
                    warnings=warnings,
                )
            except FileWriteError as exc:
                raise ValueError(str(exc)) from exc

        file_item = stored_file_ref(record, warnings=warnings)
        return require_json_object(file_item.model_dump(mode="json"), "files.create.response")

    async def _require_mutable_file(
        self,
        request: CapabilityCallRequest,
        file_id: str,
    ) -> FileRecord:
        record = await self._require_authorized_file(request, file_id)
        await authorize_file_mutation(
            record, self._execution_file_principal(request), self._authz_service
        )
        expected = request.kwargs.get("expected_checksum")
        if expected is not None and (not isinstance(expected, str) or record.checksum != expected):
            raise ValueError("File changed since read")
        return record

    async def _files_replace(self, request: CapabilityCallRequest) -> JsonObject:
        args = ReplaceFileArgs.model_validate(request.kwargs)
        record = await self._require_mutable_file(request, args.file_id)
        options = WriteOptions.model_validate(args, from_attributes=True)
        try:
            built = FileWriter(
                options=options,
                media=await self._file_media(request, args.content, args.content_mode, options),
            ).build_bytes(
                args.content,
                record.original_name,
                content_mode=args.content_mode,
            )
        except FileWriteError as exc:
            raise ValueError(str(exc)) from exc
        updated = await self._files_service.replace_content(
            record,
            built.data,
            content_type=built.content_type,
            expected_checksum=record.checksum,
        )
        return require_json_object(
            stored_file_ref(updated, warnings=built.warnings).model_dump(mode="json"),
            "files.replace.response",
        )

    async def _files_edit(self, request: CapabilityCallRequest) -> JsonObject:
        file_id = required_string(request.kwargs.get("file_id"), "file_id")
        patch = EditFileArgs.model_validate(request.kwargs)
        record = await self._require_mutable_file(request, file_id)
        handle = await FileGate(self._authz_service).open_record(
            record,
            self._execution_file_principal(request),
        )
        raw = await handle.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("files.edit supports UTF-8 text files") from exc
        edited, replacements = patch.apply(text)
        updated = await self._files_service.replace_content(
            record,
            edited.encode("utf-8"),
            content_type=record.content_type,
            expected_checksum=record.checksum,
        )
        return {
            "file_id": updated.file_id,
            "replacements": replacements,
            "file_size": updated.file_size,
            "checksum": updated.checksum,
        }

    async def _files_delete(self, request: CapabilityCallRequest) -> JsonObject:
        file_id = DeleteFileArgs.model_validate(request.kwargs).file_id
        _ = await self._require_mutable_file(request, file_id)
        deleted = await self._files_service.delete(file_id)
        if not deleted:
            raise PlatformNotFoundError(f"File not found: {file_id}")
        return {"file_id": file_id, "deleted": True}

    def _file_list_item(self, record: FileRecord) -> JsonObject:
        return {
            "file_id": record.file_id,
            "original_name": record.original_name,
            "content_type": record.content_type,
            "file_size": record.file_size,
        }

    async def _iter_visible_files(
        self, request: CapabilityCallRequest, *, name_query: str, catalog_id: str | None = None
    ) -> AsyncIterator[FileRecord]:
        principal = self._execution_file_principal(request)
        async for record in FileRecord.iter_alive(
            request.context.company_id, name_query=name_query, catalog_id=catalog_id
        ):
            if await principal_can_view_file(record, principal, self._authz_service):
                yield record

    async def _visible_company_files(
        self,
        request: CapabilityCallRequest,
        *,
        name_query: str,
        limit: int,
        glob: str | None = None,
    ) -> list[FileRecord]:
        result: list[FileRecord] = []
        async for record in self._iter_visible_files(request, name_query=name_query):
            if glob and not fnmatch.fnmatchcase(record.original_name, glob):
                continue
            result.append(record)
            if len(result) == limit:
                break
        return result

    async def _files_list(self, request: CapabilityCallRequest) -> JsonObject:
        args = ListFilesArgs.model_validate(request.kwargs)
        visible = await self._visible_company_files(request, name_query=args.name, limit=args.limit)
        return {"items": [self._file_list_item(record) for record in visible]}

    async def _files_glob(self, request: CapabilityCallRequest) -> JsonObject:
        args = GlobFilesArgs.model_validate(request.kwargs)
        visible = await self._visible_company_files(
            request, name_query=_glob_literal(args.pattern), limit=args.limit, glob=args.pattern
        )
        return {"items": [self._file_list_item(record) for record in visible]}

    async def _selected_source(
        self,
        request: CapabilityCallRequest,
        ref: FileSelection,
        *,
        embed_images: bool = False,
        archive_depth: int = 0,
        recognition: RecognitionOptions | None = None,
    ) -> MarkdownSource:
        record = await self._require_authorized_file(request, ref.file_id)
        return await read_selection(
            stored_file_ref(record), ref, embed_images=embed_images, recognition=recognition,
            archive_depth=archive_depth,
        )

    async def _files_compare(self, request: CapabilityCallRequest) -> JsonObject:
        args = CompareFilesArgs.model_validate(request.kwargs)
        async with capability_context(request.context):
            left = await self._selected_source(
                request, args.left, recognition=args.recognition, archive_depth=args.archive_depth
            )
            right = await self._selected_source(
                request, args.right, recognition=args.recognition, archive_depth=args.archive_depth
            )
            analysis = args.analysis or (ComparisonAnalysis() if args.mode != "exact" else None)
            diff = await asyncio.to_thread(
                compare_markdown, left, right,
                **({"context_lines": analysis.context_lines} if analysis else {}),
            )
            moves = await asyncio.to_thread(section_moves, left, right) if diff else []
            warnings = list(dict.fromkeys([*left.warnings, *right.warnings]))
            source_changed = (
                left.source_checksum != right.source_checksum
                if left.source_checksum and right.source_checksum else None
            )
            image_changed = (
                left.image_checksums != right.image_checksums
                if left.image_checksums or right.image_checksums else None
            )
            text_available = left.text_available and right.text_available
            if not diff and source_changed:
                warnings.append("Байты файлов различаются. Извлечённый Markdown не отражает все изменения в оригиналах.")
            if image_changed and any("не распознан" in warning for warning in warnings):
                warnings.append("Изменились байты изображений. Смысл изменений без распознавания неизвестен.")
            if not text_available:
                warnings.append("Текст не извлечён хотя бы с одной стороны. Смысловое совпадение не установлено.")
            explanations: list[str] = []
            if diff and analysis and text_available:
                changes = comparison_changes(diff)
                if len(changes) > analysis.max_changes or any(
                    len(change.evidence) > analysis.max_chars_per_change for change in changes
                ):
                    warnings.append(
                        "Объём изменений превышает лимит смыслового анализа. Сохранён полный точный отчёт."
                    )
                else:
                    turn = ProxyTurn.for_capability(request, kind="text_transform")
                    for index, change in enumerate(changes):
                        text = await self._text_transform_service.complete(
                            change.evidence, turn=turn.part(index),
                            system=analysis.instruction,
                            model=analysis.model,
                            max_output_tokens=analysis.max_output_tokens,
                        )
                        explanations.append(f"{change.address}\n{text}")
        body = diff if diff else "Различий в извлечённом Markdown нет."
        if explanations:
            explanation = "\n\n".join(explanations)
            body = f"Смысловые изменения. Выводы модели требуют проверки по указанным строкам.\n\n{explanation}"
            if args.mode == "both":
                body += f"\n\nТочные изменения\n\n{diff}"
        if moves:
            body = (
                "Перемещённые разделы с новой нумерацией. Текст совпадает, проверьте ссылки на номера.\n"
                + "\n".join(moves) + "\n\n" + body
            )
        links = "\n".join(f"{source.name} — {file_uri(source.ref)}" for source in (left, right))
        body = f"{links}\n\n{body}"
        if image_changed is not None:
            visual = "различаются" if image_changed else "совпадают"
            body = f"Байты извлечённых изображений {visual}.\n\n{body}"
        if warnings:
            body = "Сравнение неполное. " + " ".join(warnings) + "\n\n" + body
        if not args.original_name.endswith(".txt"):
            fence = "~" * (max([2, *[len(s.group()) for s in re.finditer("~+", body)]]) + 1)
            if not body.endswith("\n"):
                body += "\n"
            body = f"{fence}diff\n{body}{fence}"
        report = await self._files_create(
            request.model_copy(
                update={
                    "kwargs": {
                        "original_name": args.original_name,
                        "content": body,
                        "content_mode": "raw"
                        if args.original_name.endswith(".txt")
                        else "markdown",
                    }
                }
            ),
            sources=(left.ref, right.ref),
        )
        result = FileComparisonResult(
            file=FileRef.model_validate(report),
            changed=bool(diff),
            source_bytes_changed=source_changed,
            image_bytes_changed=image_changed,
            text_available_on_both_sides=text_available,
            moved_sections=len(moves),
            complete=not warnings,
            warnings=warnings,
            left=left.ref,
            right=right.ref,
        )
        return require_json_object(result.model_dump(mode="json", exclude_unset=True), "files.compare.response")

    async def _grep_inputs(
        self, request: CapabilityCallRequest, args: GrepFilesArgs
    ) -> AsyncIterator[tuple[FileSelection, FileRecord]]:
        if args.refs:
            for ref in args.refs:
                yield ref, await self._require_authorized_file(request, ref.file_id)
            return
        name = "" if args.archive_depth else args.name
        if not args.archive_depth and not name and args.glob:
            name = _glob_literal(args.glob)
        async for record in self._iter_visible_files(
            request, name_query=name, catalog_id=args.catalog_id
        ):
            yield FileSelection(file_id=record.file_id, checksum=record.checksum), record

    async def _search_files(
        self, request: CapabilityCallRequest, args: GrepFilesArgs, *, export: bool = False
    ) -> MarkdownSearch:
        search = MarkdownSearch(args, export=export)
        async with capability_context(request.context):
            async for ref, record in self._grep_inputs(request, args):
                await search.scan(stored_file_ref(record), ref)
                if search.finished:
                    break
        if args.output == "exists" and search.result.complete and not search.result.exists:
            search.result.exists = False
        return search

    async def _files_grep(self, request: CapabilityCallRequest) -> JsonObject:
        search = await self._search_files(request, GrepFilesArgs.model_validate(request.kwargs))
        return require_json_object(search.result.model_dump(mode="json"), "files.grep.response")

    async def _read_record(
        self, request: CapabilityCallRequest, *, max_bytes: int | None = None,
    ) -> tuple[FileRecord, bytes]:
        file_id = required_string(request.kwargs.get("file_id"), "file_id")
        record = await self._require_authorized_file(request, file_id)
        if max_bytes is not None and record.file_size > max_bytes:
            raise HTTPException(status_code=422, detail=f"File exceeds {max_bytes} bytes")
        handle = await FileGate(self._authz_service).open_record(
            record,
            self._execution_file_principal(request),
        )
        return record, await handle.read_bytes()

    async def _read_viz(self, request: CapabilityCallRequest) -> JsonObject:
        record, content = await self._read_record(request, max_bytes=VIZ_MAX_BYTES)
        try:
            document = parse_viz_document_bytes(content)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"file": stored_file_ref(record).to_json_object(), "document": document.model_dump(mode="json")}

    async def _write_viz(self, request: CapabilityCallRequest) -> JsonObject:
        document = VizDocument.model_validate(request.kwargs.get("document"))
        content = document.model_dump_json(indent=2)
        if len(content.encode()) > VIZ_MAX_BYTES:
            raise HTTPException(status_code=422, detail=f"File exceeds {VIZ_MAX_BYTES} bytes")
        return await self._files_create(request.model_copy(update={"kwargs": {
            "original_name": required_string(request.kwargs.get("original_name"), "original_name"),
            "content": content, "content_mode": "raw",
        }}))

    async def _files_get_bytes(self, request: CapabilityCallRequest) -> JsonObject:
        record, content = await self._read_record(request)

        return {
            "content_base64": base64.b64encode(content).decode("ascii"),
            "content_type": record.content_type,
            "file_name": record.original_name,
        }

    async def _files_get_metadata(self, request: CapabilityCallRequest) -> JsonObject:
        file_id = required_string(request.kwargs.get("file_id"), "file_id")
        record = await self._require_authorized_file(request, file_id)
        return require_json_object(
            stored_file_ref(record).model_dump(mode="json"),
            "files.get_metadata.response",
        )

    async def _files_read(self, request: CapabilityCallRequest) -> JsonObject:
        payload = dict(request.kwargs)
        if "names" in payload:
            raise ValueError("files.read does not accept names; pass file_ids")
        if "file_id" in payload:
            raise ValueError("files.read does not accept file_id; pass file_ids")
        file_ids_raw = payload.pop("file_ids", None)
        args = ReadFileArgs.model_validate(ReadFileInput.model_validate(payload).model_dump())
        selections = list(args.refs)
        if file_ids_raw is not None:
            if selections or args.cursors or not isinstance(file_ids_raw, list):
                raise ValueError("Select by file_ids, refs or cursors")
            for fid in file_ids_raw:
                if not isinstance(fid, str) or not fid.strip():
                    raise ValueError("file_ids items must be non-empty strings")
                selections.append(
                    FileSelection(file_id=fid, page_start=args.page_start, page_end=args.page_end)
                )
        positions: list[_ReadPosition] = []
        for cursor in args.cursors:
            stored = await self._redis_client.get(_position_key(request, cursor))
            if stored is None:
                raise ValueError("Unknown or expired read cursor")
            saved = _ReadPosition.model_validate_json(stored)
            if not args.allow_models and saved.args.allow_models:
                raise ValueError("Start a new read with allow_models=false")
            positions.append(saved)
        if not positions and not selections:
            raise ValueError("file_ids, refs or cursors must be a non-empty list")
        if 0 < args.budget < len(positions or selections):
            raise ValueError("Provide at least one character per file or use budget=0 for overview")
        if not positions:
            positions = [
                _ReadPosition(
                    selection=ref,
                    args=args.model_copy(
                        update={
                            "refs": [],
                            "page_start": ref.page_start,
                            "page_end": ref.page_end,
                        }
                    ),
                )
                for ref in selections
            ]

        async with capability_context(request.context):
            envelope = ReadFileEnvelope(
                success=True,
                tool="read_file",
                files_processed=len(positions),
                budget=args.budget,
                result_chars_returned=0,
            )
            left = args.budget
            limits = ArchiveBudget()
            for index, position in enumerate(positions):
                ref = position.selection
                try:
                    record = await self._require_authorized_file(request, ref.file_id)
                except (PlatformAccessDeniedError, PlatformNotFoundError):
                    if len(positions) == 1:
                        raise
                    envelope.files.append(failed_file_result(ref.file_id, "File unavailable"))
                    envelope.names.append("")
                    continue
                if ref.checksum and record.checksum != ref.checksum:
                    if len(positions) == 1:
                        raise ValueError("File changed since read")
                    envelope.files.append(failed_file_result(
                        ref.file_id, "File changed since read", name=record.original_name
                    ))
                    envelope.names.append(record.original_name)
                    continue
                budget = left // (len(positions) - index)
                if args.cursors:
                    budget = min(budget, position.args.budget)
                options = position.args.model_copy(
                    update={"budget": budget, "names": [record.original_name]}
                )
                if ref.path or ref.ocr_id:
                    options = options.model_copy(update={"refs": [ref]})
                # Resuming a page must not grant fresh expansion bytes. Directory metadata is
                # counted per request so that listing a large archive can still be paginated.
                with limits.window(position.remaining_archive_bytes) as window:
                    batch = await read_files_to_envelope(
                        [stored_file_ref(record)], options, tool_name="read_file", archive_budget=window,
                        summary_turn=(
                            ProxyTurn.for_capability(request, kind="text_transform").part(index)
                            if options.page_summarizations else None
                        ),
                    )
                file = batch.files[0]
                if file.continuation.has_more and file.truncated and budget:
                    cursor = uuid.uuid4().hex
                    start = file.continuation.next_page_start
                    resume = _ReadPosition(
                        remaining_archive_bytes=window.remaining_bytes,
                        selection=ref.model_copy(
                            update={"checksum": record.checksum, "page_start": start}
                        ),
                        args=options.model_copy(
                            update={
                                "refs": [],
                                "page_start": start,
                                "page_offset": file.continuation.next_offset,
                                "budget": max(options.budget, file.continuation.minimum_budget or 0),
                            }
                        ),
                    )
                    if not await self._redis_client.set(
                        _position_key(request, cursor), resume.model_dump_json(), ttl=3600
                    ):
                        raise FileReadError("Cannot save read cursor")
                    file.continuation.cursor = cursor
                    minimum = file.continuation.minimum_budget
                    extra = f", budget={minimum}" if minimum and minimum > budget else ""
                    file.continuation.next_actions = [f'read_file(cursors=["{cursor}"]{extra})']
                envelope.files.append(file)
                envelope.names.append(record.original_name)
                left -= batch.result_chars_returned
                envelope.result_chars_returned += batch.result_chars_returned
            envelope.success = all(file.success for file in envelope.files)
        return require_json_object(envelope.model_dump(mode="json"), "files.read.response")

    def _session_image_client(
        self, request: CapabilityCallRequest, model: str | None
    ) -> ImageGenClient:
        return ImageGenClient(
            self._llm_runtime, self._image_gen, model=model, output_spec=_session_output_spec(request)
        )

    async def _files_locate_image_regions(self, request: CapabilityCallRequest) -> JsonObject:
        args = LocateImageRegionsArgs.model_validate(request.kwargs)
        require_image_gen_enabled(self._image_gen, usage="files.locate_image_regions")
        async with capability_context(request.context):
            for file_id in photo_source_ids(args.sections):
                _ = await self._require_authorized_file(request, file_id)
            located = await locate_image_regions(
                self._session_image_client(request, args.model),
                turn=ProxyTurn.for_capability(request, kind="image_transform"),
                sections=args.sections,
                crop_prompt_template=args.crop_prompt_template,
                files_service=self._files_service,
                studio_prompt_template=args.studio_prompt_template,
                include_bytes_b64=args.include_bytes_b64,
            )
        return {"sections": located}

    async def _files_materialize_image_regions(self, request: CapabilityCallRequest) -> JsonObject:
        args = MaterializeImageRegionsArgs.model_validate(request.kwargs)
        async with capability_context(request.context):
            for file_id in photo_source_ids(args.sections).union(args.attachment_file_ids):
                _ = await self._require_authorized_file(request, file_id)
            materialized = await materialize_image_regions(
                self._files_service,
                sections=args.sections,
                attachment_file_ids=args.attachment_file_ids,
                include_bytes_b64=args.include_bytes_b64,
                output_spec=_session_output_spec(request),
            )
        return {"sections": materialized}

    async def _resolve_image_gen_reference_ids(
        self,
        refs: list[ImageGenReference],
    ) -> list[str]:
        """references[{file_id,page?}] → file_ids картинок; page растризует PDF-страницу."""
        company_id = require_active_company().company_id
        record_cache: dict[str, FileRecord] = {}
        page_ref_cache: dict[tuple[str, int], str] = {}
        file_ids: list[str] = []
        for ref in refs:
            if ref.page is None:
                file_ids.append(ref.file_id)
                continue
            file_ids.append(
                await persist_page_reference(
                    self._files_service,
                    source_file_id=ref.file_id,
                    page=ref.page,
                    company_id=company_id,
                    record_cache=record_cache,
                    page_ref_cache=page_ref_cache,
                )
            )
        return file_ids

    async def _image_gen_result_files(
        self,
        request: CapabilityCallRequest,
        file_ids: list[str],
        *,
        include_bytes_b64: bool,
    ) -> JsonArray:
        out: JsonArray = []
        for file_id in file_ids:
            record = await self._require_authorized_file(request, file_id)
            if not record.content_type.startswith("image/"):
                raise ValueError(f"Expected an image file: {file_id}")
            entry: JsonObject = require_json_object(
                stored_file_ref(record).model_dump(mode="json"),
                "images.result.file",
            )
            if include_bytes_b64:
                raw, _name = await read_stored_file_by_id(file_id)
                entry["bytes_b64"] = base64.b64encode(raw).decode("ascii")
            out.append(entry)
        return out

    def _require_image_gen_enabled(self) -> None:
        require_image_gen_enabled(self._image_gen, usage="images.*")

    async def _images_generate(self, request: CapabilityCallRequest) -> JsonObject:
        return await self._run_image_operation(request, ImagesGenerateArgs.model_validate(request.kwargs))

    async def _images_edit(self, request: CapabilityCallRequest) -> JsonObject:
        return await self._run_image_operation(request, ImagesEditArgs.model_validate(request.kwargs))

    async def _run_image_operation(
        self, request: CapabilityCallRequest, args: ImagesGenerateArgs
    ) -> JsonObject:
        self._require_image_gen_enabled()
        async with capability_context(request.context):
            client = self._session_image_client(request, args.model)
            turn = ProxyTurn.for_capability(request, kind="image_transform")
            spec_kwargs = args.model_dump(exclude={"model", "include_bytes_b64", "references"})
            if isinstance(args, ImagesEditArgs):
                if args.mask_file_id:
                    _ = await self._require_authorized_file(request, args.mask_file_id)
                for ref in args.references:
                    _ = await self._require_authorized_file(request, ref.file_id)
                spec_kwargs["references"] = tuple(await self._resolve_image_gen_reference_ids(args.references))
                result = await client.edit(ImageGenSpec.model_validate(spec_kwargs), turn=turn)
            else:
                result = await client.generate(ImageGenSpec.model_validate(spec_kwargs), turn=turn)
            files = await self._image_gen_result_files(
                request, result.file_ids, include_bytes_b64=args.include_bytes_b64
            )
        response: JsonObject = {"files": files}
        if result.text is not None:
            response["text"] = result.text
        return response

    async def _files_fill_docx_template(self, request: CapabilityCallRequest) -> JsonObject:
        args = FillTemplateRequest.model_validate(request.kwargs)
        async with capability_context(request.context):
            template = await self._require_authorized_file(request, args.file_id)
            if args.expected_checksum and args.expected_checksum != template.checksum:
                raise ValueError("Template changed since read")
            source = FileSelection(file_id=template.file_id, checksum=template.checksum)
            delivery_id = input_digest = None
            if args.row_key:
                version = sha256(source.model_dump_json().encode()).hexdigest()
                delivery_id = f"docx:{version}:{args.row_key}"
                values = json.dumps([args.variables, args.strict], sort_keys=True, allow_nan=False)
                input_digest = sha256(values.encode()).hexdigest()
            writer = self._session_writer(request, (source,), delivery_id=delivery_id)
            try:
                record = await DocxTemplater().fill_and_create(
                    file_ref=stored_file_ref(template),
                    context=args.variables,
                    output_original_name=args.output_original_name,
                    strict=args.strict,
                    public=False,
                    writer=writer,
                    input_digest=input_digest,
                )
            except FileWriteError as exc:
                raise ValueError(str(exc)) from exc
        file_item = stored_file_ref(record)
        return require_json_object(
            file_item.model_dump(mode="json"), "files.fill_docx_template.response"
        )

    async def _voice_transcribe_audio(self, request: CapabilityCallRequest) -> JsonObject:
        file_id = required_string(request.kwargs.get("file_id"), "file_id")
        language = optional_string(request.kwargs.get("language"), "language")
        provider = optional_string(request.kwargs.get("provider"), "provider")
        model = optional_string(request.kwargs.get("model"), "model")

        async with capability_context(request.context) as context:
            company = require_active_company()
            record = await self._require_authorized_file(request, file_id)
            handle = await FileGate(self._authz_service).open_record(
                record,
                self._execution_file_principal(request),
            )
            audio_bytes = await handle.read_bytes()

            selected = FlowSpeechSettings.model_validate({"stt": {
                "provider": provider, "model": model, "language": language,
            }})
            recognition, _, _ = _execution_speech(request, selected).overrides()
            result = await transcribe_audio_bytes(
                company_id=company.company_id,
                audio_bytes=audio_bytes,
                file_name=record.original_name,
                content_type=record.content_type,
                override=recognition,
                language=recognition.language,
            )

            try:
                audio_seconds = await probe_audio_duration_seconds_from_upload(
                    data=audio_bytes,
                    file_name=record.original_name,
                )
            except ValueError:
                audio_seconds = 0.0
            if audio_seconds > 0:
                await record_stt_usage_span(
                    user=context.user,
                    company=company,
                    provider=result.provider,
                    audio_seconds=audio_seconds,
                    cost_origin=COST_ORIGIN_PLATFORM,
                    extra_attributes={
                        "endpoint": "sandbox.capability.voice.transcribe_audio",
                        "file_id": file_id,
                    },
                )

        return {"text": result.text or ""}

    async def _voice_synthesize_speech(self, request: CapabilityCallRequest) -> JsonObject:
        text = required_string(request.kwargs.get("text"), "text")
        voice = optional_string(request.kwargs.get("voice"), "voice")
        language = optional_string(request.kwargs.get("language"), "language")
        provider = optional_string(request.kwargs.get("provider"), "provider")
        model = optional_string(request.kwargs.get("model"), "model")
        response_format = optional_string(request.kwargs.get("response_format"), "response_format")
        file_name = optional_string(request.kwargs.get("file_name"), "file_name")

        async with capability_context(request.context) as context:
            company = require_active_company()
            selected = FlowSpeechSettings.model_validate({"tts": {
                "provider": provider, "model": model, "language": language,
                "voice": voice, "response_format": response_format,
            }})
            _, synthesis, _ = _execution_speech(request, selected).overrides()
            result = await synthesize_speech_audio(
                company_id=company.company_id,
                text=text,
                override=synthesis,
            )

            ext = result.response_format or "wav"
            original_name = file_name if file_name else f"tts_{uuid.uuid4().hex[:12]}.{ext}"
            spec = FileCreateSpec(
                source_kind=FileSourceKind.GENERATED_EPHEMERAL,
                source_ref=FileSourceRef(),
                retention=default_retention_for_source(FileSourceKind.GENERATED_EPHEMERAL),
                post_create=FilePostCreate(is_public=False),
            )
            record = await self._files_service.create(
                spec=spec,
                data=result.audio_bytes,
                original_name=original_name,
                content_type=result.mime_type,
            )
            await record_tts_usage_span(
                user=context.user,
                company=company,
                provider=result.provider,
                char_count=len(text),
                cost_origin=COST_ORIGIN_PLATFORM,
                extra_attributes={
                    "endpoint": "sandbox.capability.voice.synthesize_speech",
                    "file_id": record.file_id,
                },
            )

        return {"file_id": record.file_id}
