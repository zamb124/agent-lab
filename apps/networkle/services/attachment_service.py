"""
Универсальный сервис для вложений.

Работает для ВСЕХ entities (любого типа).
"""


from apps.networkle.constants_graph import NOTE_ROOT_ENTITY_TYPE_ID
from apps.networkle.models.networkle_entity import NetworkleEntity, index_networkle_entity
from apps.networkle.services.file_text_reader import load_text_from_bytes
from apps.networkle.services.networkle_note_broadcast import broadcast_networkle_note_event
from apps.networkle.services.note_attachment_description import (
    merge_attachment_extracted_into_description,
)
from apps.networkle.services.note_markdown_format_schedule import schedule_note_markdown_format
from core.authz.service import AuthzService
from core.clients.rag_client import RagClient
from core.context import get_context
from core.errors.boundary import PlatformConflictError
from core.files.models import FileRecord
from core.files.object_store.gate import FileGate
from core.files.object_store.principals import SystemPrincipal
from core.files.service import FilesService
from core.logging import get_logger
from core.rag import BaseRAGProvider
from core.types import JsonObject

logger = get_logger(__name__)


class AttachmentService:
    """
    Универсальный сервис для вложений.

    Работает через entity_id (независимо от типа).
    """

    def __init__(
        self,
        rag: BaseRAGProvider,
        authz: AuthzService,
        files_service: FilesService,
        rag_client: RagClient,
    ) -> None:
        self._entity_rag: BaseRAGProvider = rag
        self._authz: AuthzService = authz
        self._files_service: FilesService = files_service
        self._rag: RagClient = rag_client

    def _get_company_id(self) -> str:
        context = get_context()
        if not context or not context.active_company:
            raise ValueError("No active company")
        return context.active_company.company_id

    async def add_attachment(
        self,
        entity_id: str,
        file_id: str,
    ) -> JsonObject:
        """Привязывает уже загруженный FileRecord к entity."""
        cleaned_file_id = file_id.strip()
        if cleaned_file_id == "":
            raise ValueError("file_id is required")

        context = get_context()
        if context is None:
            raise ValueError("No request context")
        company_id = self._get_company_id()

        entity = await NetworkleEntity.get(entity_id)

        if not entity:
            raise ValueError(f"Entity not found: {entity_id}")

        namespace = entity.namespace.strip()
        if namespace == "":
            raise ValueError(f"Entity {entity_id} has empty namespace")
        record = await self._files_service.get(cleaned_file_id)
        if record.company_id != company_id:
            raise ValueError(f"file {cleaned_file_id} belongs to another company")

        filename = record.original_name
        metadata: JsonObject = {
            "entity_id": entity_id,
            "entity_type": entity.entity_type,
            "entity_subtype": entity.entity_subtype or "",
            "company_id": company_id,
            "filename": filename,
            "ttl_seconds": 0,
        }

        document_id = record.file_id

        index_response = await self._rag.index_file(
            namespace, document_id, metadata=metadata, document_name=filename,
        )

        imported_text = None
        if (
            entity.entity_type == NOTE_ROOT_ENTITY_TYPE_ID
            and not (entity.description or "").strip()
            and document_id not in entity.attachment_ids
        ):
            file_data = await self._download_file_bytes(record)
            try:
                raw_text = await load_text_from_bytes(file_data, filename)
            except Exception as exc:
                logger.warning(
                    "networkle.note.attachment.text.extract.failed",
                    entity_id=entity_id,
                    filename=filename,
                    error=str(exc),
                )
            else:
                imported_text = merge_attachment_extracted_into_description(None, filename, raw_text)

        merged = await self._change_files(entity, document_id, add=True, imported_text=imported_text)
        await index_networkle_entity(self._entity_rag, merged, replace=True)
        if entity.entity_type == NOTE_ROOT_ENTITY_TYPE_ID:
            note_date_iso = merged.note_date.isoformat() if merged.note_date is not None else None
            await broadcast_networkle_note_event(
                company_id=merged.company_id,
                namespace=merged.namespace,
                note_id=merged.entity_id,
                note_date_iso=note_date_iso,
                action="updated",
                note=merged,
                authz=self._authz,
            )

        markdown_format_queued = False
        if imported_text and merged.description == imported_text:
            markdown_format_queued = await schedule_note_markdown_format(
                imported_text=imported_text,
                authz=self._authz,
                note_id=entity_id,
                company_id=company_id,
                namespace=namespace,
            )

        logger.info(
            "networkle.attachment.added.type.doc_id",
            filename=filename,
            entity_id=entity_id,
            type_value=entity.full_type,
            doc_id=document_id,
        )

        status = index_response.get("status")
        if not isinstance(status, str) or status.strip() == "":
            raise ValueError("RAG index_file response.status required")
        task_id = index_response.get("task_id")
        if task_id is not None and not isinstance(task_id, str):
            raise ValueError("RAG index_file response.task_id must be string")
        return {
            "document_id": document_id,
            "filename": filename,
            "status": status,
            "task_id": task_id,
            "markdown_format_queued": markdown_format_queued,
        }

    async def _change_files(
        self, entity: NetworkleEntity, document_id: str, *, add: bool, imported_text: str | None = None,
    ) -> NetworkleEntity:
        # Indexing can take longer than autosave. Rebase only the file change on the latest revision.
        for _ in range(3):
            if (document_id in entity.attachment_ids) == add:
                return entity
            if add:
                entity.attachment_ids.append(document_id)
            else:
                entity.attachment_ids.remove(document_id)
            saved = await NetworkleEntity.update_attachments_if_current(entity, imported_text=imported_text)
            if saved is not None:
                return saved
            fresh = await NetworkleEntity.get(entity.entity_id)
            if fresh is None or fresh.namespace != entity.namespace or fresh.company_id != entity.company_id:
                break
            entity = fresh
            imported_text = None
        raise PlatformConflictError("Entity changed while updating attachments")

    async def _download_file_bytes(self, record: FileRecord) -> bytes:
        if record.storage_id == "" or record.s3_key == "":
            raise ValueError(f"file {record.file_id} has no storage location")
        if record.company_id is None or record.company_id == "":
            raise ValueError(f"file {record.file_id} has no company_id")
        handle = await FileGate().open_record(
            record,
            SystemPrincipal(company_id=record.company_id),
        )
        return await handle.read_bytes()


    async def remove_attachment(
        self,
        entity_id: str,
        document_id: str,
    ) -> None:
        context = get_context()
        if context is None:
            raise ValueError("No request context")

        entity = await NetworkleEntity.get(entity_id)

        if entity is None or document_id not in entity.attachment_ids:
            raise LookupError(f"Attachment not found: {document_id} for {entity_id}")

        namespace = entity.namespace.strip()
        if namespace == "":
            raise ValueError(f"Entity {entity_id} has empty namespace")
        _ = await self._rag.delete_document_index(namespace, document_id)

        entity = await self._change_files(entity, document_id, add=False)
        await index_networkle_entity(self._entity_rag, entity, replace=True)
        if entity.entity_type == NOTE_ROOT_ENTITY_TYPE_ID:
            note_date_iso = entity.note_date.isoformat() if entity.note_date is not None else None
            await broadcast_networkle_note_event(
                company_id=entity.company_id,
                namespace=entity.namespace,
                note_id=entity.entity_id,
                note_date_iso=note_date_iso,
                action="updated",
                note=entity,
                authz=self._authz,
            )

        logger.info("networkle.attachment.removed", document_id=document_id, entity_id=entity_id)

    async def get_attachments(
        self,
        entity_id: str,
    ) -> list[JsonObject]:
        """Получает список attachments entity"""
        entity = await NetworkleEntity.get(entity_id)

        if not entity:
            raise ValueError(f"Entity not found: {entity_id}")

        if not entity.attachment_ids:
            return []

        attachments: list[JsonObject] = []
        files = await FileRecord.get_many(entity.attachment_ids)
        for doc_id in entity.attachment_ids:
            record = files.get(doc_id)
            if record is None or record.deleted_at is not None or record.company_id != entity.company_id:
                attachments.append({
                    "document_id": doc_id,
                    "filename": "missing",
                    "status": "missing",
                    "metadata": {"orphaned_attachment": True},
                    "size_bytes": 0,
                    "content_type": "",
                    "download_url": "",
                })
                continue
            attachments.append({
                "document_id": doc_id,
                "filename": record.original_name,
                "status": record.status.value,
                "metadata": record.metadata,
                "size_bytes": record.file_size,
                "content_type": record.content_type,
                "download_url": record.url,
            })

        return attachments

    async def delete_all_attachments(
        self,
        entity_id: str,
    ) -> int:
        """Удаляет все attachments entity (для каскадного удаления)"""
        entity = await NetworkleEntity.get(entity_id)

        if not entity or not entity.attachment_ids:
            return 0

        deleted_count = 0

        for doc_id in list(entity.attachment_ids):
            await self.remove_attachment(entity_id, doc_id)
            deleted_count += 1

        logger.info("networkle.attachment.deleted_for_entity", entity_id=entity_id, deleted_count=deleted_count)
        return deleted_count
