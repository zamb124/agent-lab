"""Derive review captions from authorized resources, never from assistant prose.

The raw argument remains the target. A caption is display-only, but it forms
part of the server's consent snapshot so a changed target needs a new review.
"""
import asyncio
import re
from typing import Protocol

import httpx2
from pydantic import BaseModel

from apps.flows.src.services.flows_client import FlowsClient
from apps.flows.src.services.google_workspace_client import GoogleWorkspaceClient
from apps.flows.src.services.schedule_service import ScheduleService
from apps.flows.src.state import ExecutionState
from core.clients.datasource_client import DatasourceClient
from core.clients.documents_client import DocumentsClient
from core.clients.files_client import FilesClient
from core.clients.google_docs_client import GoogleDocsClient, GoogleDocsClientError
from core.clients.google_sheets_client import GoogleSheetsApiError, GoogleSheetsClient
from core.clients.mail_client import MailClient
from core.clients.networkle_client import NetworkleClient
from core.clients.service_client import ServiceClientError
from core.clients.stock_client import StockClient
from core.clients.sync_client import SyncClient
from core.clients.wiki_client import WikiClient
from core.context import require_active_company, resolve_namespace_or_raise
from core.identity.team_operations import team_members
from core.logging import get_logger
from core.mail.exceptions import MailError
from core.types import JsonObject, JsonValue
from core.utils.time import parse_instant
from core.worktracker.models import Board
from core.worktracker.service import WorkItemService

logger = get_logger(__name__)

_ENTITY_FIELDS = {"entity_id", "note_id", "source_entity_id", "target_entity_id", "survivor_entity_id"}
_STOCK_FIELDS = {"transfer_id", "warehouse_id", "operation_type_id", "location_id", "location_dest_id",
                 "uom_id", "move_id", "product_id"}
_NESTED = {
    "stock_transfers_create": ("moves", {"product_id", "uom_id", "location_id", "location_dest_id"}),
    "images_edit": ("references", {"file_id"}),
    "networkle_memory_import": ("selections", {"file_id"}),
    "files_materialize_image_regions": ("sections", {"file_id"}),
    "files_locate_image_regions": ("sections", {"file_id"}),
}
_REF_FIELDS = _ENTITY_FIELDS | _STOCK_FIELDS | {
    "flow_id",
    "relationship_id", "uid", "thread_id", "wiki_comment_id", "datasource_id", "suggest_id",
    "wiki_page_id", "parent_page_id", "wiki_revision_id", "file_id", "catalog_id", "resource_id",
    "board_id", "work_item_id", "work_queue_id", "mailbox_binding_id", "schedule_task_id",
    "channel_id", "message_id", "root_message_id", "user_id", "assignee_user_id", "peer_user_id",
}


class ReviewSource(Protocol):
    name: str
    parameters_model: type[BaseModel] | None

    def bound_client[T](self, kind: type[T]) -> T | None: ...


def _exact(value: JsonValue, key: str, expected: str) -> JsonObject:
    return value if isinstance(value, dict) and value.get(key) == expected else {}


def _item(result: JsonObject, key: str, expected: str) -> JsonObject:
    items = result.get("items")
    if isinstance(items, list):
        for row in items:
            if matched := _exact(row, key, expected):
                return matched
    return {}


async def _entity_name(client: NetworkleClient, ref: str, namespace: str | None = None) -> str | None:
    ns = namespace or resolve_namespace_or_raise()
    entity = _exact((await client.get_entity(ref, namespace=ns)).get("entity"), "entity_id", ref)
    if entity.get("company_id") != require_active_company().company_id or entity.get("namespace") != ns:
        return None
    name = entity.get("name")
    return name if isinstance(name, str) and name.strip() else None


async def _network_caption(
    client: NetworkleClient, field: str, ref: str, namespace: JsonValue,
) -> str | None:
    if field == "suggest_id":
        ns = namespace if isinstance(namespace, str) and namespace else resolve_namespace_or_raise()
        item = _item(await client.list_suggests(namespace=ns), field, ref)
        payload = item.get("payload")
        if item.get("suggest_type") != "memory_contradiction" or not isinstance(payload, dict):
            return None
        previous_id, replacement_id = payload.get("superseded_observation_id"), payload.get("superseding_observation_id")
        if not isinstance(previous_id, str) or not isinstance(replacement_id, str):
            return None
        left, right = await asyncio.gather(_entity_name(client, previous_id, ns), _entity_name(client, replacement_id, ns))
        return f"{left} → {right}" if left and right else None
    if field in _ENTITY_FIELDS:
        return await _entity_name(client, ref)
    if field != "relationship_id":
        return None
    row = _item(await client.list_relationships(), field, ref)
    source, target = row.get("source_entity_id"), row.get("target_entity_id")
    if not isinstance(source, str) or not isinstance(target, str):
        return None
    left, right = await asyncio.gather(_entity_name(client, source), _entity_name(client, target))
    return f"{left} → {right}" if left and right else None


async def _stock_caption(stock: StockClient, args: JsonObject, field: str, ref: str) -> JsonValue:
    if field == "transfer_id":
        detail = await stock.transfer(ref)
        return _exact(detail.get("transfer"), field, ref).get("name")
    if field == "warehouse_id":
        return _exact(await stock.warehouse(ref), field, ref).get("name")
    if field == "operation_type_id":
        warehouse = args.get("warehouse_id")
        if isinstance(warehouse, str) and warehouse:
            row = _item(await stock.operations(warehouse), field, ref)
            return _exact(row, "warehouse_id", warehouse).get("name")
    if field in {"location_id", "location_dest_id"}:
        location = _exact(await stock.location(ref), "location_id", ref)
        return location.get("complete_name") or location.get("name")
    if field == "product_id":
        return _exact(await stock.product(ref), field, ref).get("name")
    if field == "uom_id":
        return _item(await stock.units(), field, ref).get("name")
    if field == "move_id":
        move = _item(await stock.recent_moves(), field, ref)
        transfer, product = move.get("transfer_id"), move.get("product_id")
        if isinstance(transfer, str) and isinstance(product, str):
            detail, item = await asyncio.gather(stock.transfer(transfer), stock.product(product))
            number = _exact(detail.get("transfer"), "transfer_id", transfer).get("name")
            title = _exact(item, "product_id", product).get("name")
            if number and title:
                return f"{number} · {title} × {move.get('product_qty')}"
    return None


def _nested_refs(value: JsonValue, fields: set[str]) -> list[tuple[str, str]]:
    """Only labelled leaf values are looked up. Bound both depth and fan-out."""
    found: dict[tuple[str, str], None] = {}

    def walk(item: JsonValue, depth: int) -> None:
        if depth > 7 or len(found) >= 12:
            return
        if isinstance(item, list):
            for entry in item[:12]:
                walk(entry, depth + 1)
        if isinstance(item, dict):
            for key, child in item.items():
                if key in fields and isinstance(child, str) and child.strip() and len(found) < 12:
                    found[(key, child)] = None
                elif key in {"items", "photo", "ref"}:
                    walk(child, depth + 1)

    walk(value, 0)
    return list(found)


async def _caption(
    tool: ReviewSource, state: ExecutionState, args: JsonObject, field: str, ref: str,
) -> JsonValue:
    domain = tool.name.partition("_")[0]
    if field == "flow_id" and tool.name in {"flows_revise_assistant", "flows_run_assistant"}:
        if (flows := tool.bound_client(FlowsClient)) and re.fullmatch(r"agent_[a-f0-9]{32}", ref):
            flow = await flows.load_flow_config(ref)
            if flow.flow_id == ref and flow.company_id == require_active_company().company_id:
                return flow.name
    if domain == "stock" and field in _STOCK_FIELDS and (stock := tool.bound_client(StockClient)):
        return await _stock_caption(stock, args, field, ref)
    if field == "file_id" and tool.name in _NESTED and (files := tool.bound_client(FilesClient)):
        current = next((f for f in state.files if f.file_id == ref), None)
        file = current or await files.get_metadata(ref)
        return file.original_name if file.file_id == ref else None
    if field in {"user_id", "assignee_user_id", "peer_user_id"}:
        members = await team_members(require_active_company(), user_id=ref)
        return members[0].name if members else None
    if domain == "db" and field == "datasource_id" and (db := tool.bound_client(DatasourceClient)):
        connection = await db.get_connection(ref)
        if connection.datasource_id == ref and connection.company_id == require_active_company().company_id:
            return connection.name
    if domain == "work" and (work := tool.bound_client(WorkItemService)):
        company_id = require_active_company().company_id
        if field == "board_id":
            return (await Board.require_in_company(company_id, ref)).name
        if field == "work_item_id":
            return (await work.require_visible(company_id, ref, state.user_id)).title
        if field == "work_queue_id":
            queues = await work.list_queues(company_id, user_id=state.user_id)
            return next((queue.name for queue in queues if queue.work_queue_id == ref), None)
    if domain == "mail" and (mail := tool.bound_client(MailClient)):
        if field == "mailbox_binding_id":
            bindings = await mail.list_accessible_bindings()
            return next((row.get("email_address") for row in bindings if row.get(field) == ref), None)
        if field == "uid":
            binding, folder = args.get("mailbox_binding_id"), args.get("folder", "INBOX")
            if isinstance(binding, str) and binding and isinstance(folder, str) and folder:
                # The local index is read-only. Opening an IMAP message could mark it as read.
                inbox = await mail.list_messages(mailbox_binding_id=binding, folder=folder)
                return _item(inbox, field, ref).get("subject")
    if tool.name == "cancel_scheduled_task" and field == "schedule_task_id":
        if scheduler := tool.bound_client(ScheduleService):
            tasks = await scheduler.list_tasks(state.session_id)
            return next((
                task.content for task in tasks
                if task.schedule_task_id == ref and task.user_id == state.user_id and task.content_type == "message"
            ), None)
    if domain == "documents" and (office := tool.bound_client(DocumentsClient)):
        if field == "catalog_id" or (field == "resource_id" and args.get("resource_kind") == "catalog"):
            return _exact(await office.get_catalog(ref), "catalog_id", ref).get("title")
        if field == "file_id" or (field == "resource_id" and args.get("resource_kind") == "document"):
            if tool.name in {"documents_restore", "documents_permanent_delete"}:
                return _item(await office.list_deleted(), "file_id", ref).get("title")
            metadata = _exact(await office.get_metadata(ref), "file_id", ref)
            return _exact(metadata.get("file"), "file_id", ref).get("original_name")
    if domain == "wiki" and (wiki := tool.bound_client(WikiClient)):
        if field == "wiki_comment_id":
            comment = _exact(await wiki.get_comment(ref), field, ref)
            return comment.get("body_markdown")
        if field == "wiki_revision_id":
            revision = _exact(await wiki.get_revision(ref), field, ref)
            title, created = revision.get("title"), revision.get("created_at")
            if isinstance(title, str) and title.strip() and isinstance(created, str):
                return f"{title.strip()} · {parse_instant(created):%Y-%m-%d %H:%M:%S} UTC"
            return title
        if field in {"wiki_page_id", "parent_page_id"}:
            if tool.name == "wiki_restore_page":
                return _item(await wiki.list_deleted(), "wiki_page_id", ref).get("title")
            page = _exact((await wiki.get_page(ref)).get("page"), "wiki_page_id", ref)
            if not page or page.get("title"):
                return page.get("title")
            # An imported page may keep its only title as the first Markdown heading.
            body = _exact(await wiki.get_markdown(ref), "wiki_page_id", ref).get("markdown")
            if isinstance(body, str) and body.startswith("# "):
                return body.partition("\n")[0][2:258]
    if domain == "networkle" and (network := tool.bound_client(NetworkleClient)):
        return await _network_caption(network, field, ref, args.get("namespace"))
    if domain == "sync" and (sync := tool.bound_client(SyncClient)):
        # Bound the read. Never use a similarly named channel or a neighbouring message.
        if field == "channel_id":
            return _item(await sync.list_channels(), field, ref).get("name")
        channel = args.get("channel_id")
        if not isinstance(channel, str) or not channel:
            return None
        if field == "thread_id":
            thread = _exact(await sync.get_thread(ref), field, ref)
            return _exact(thread, "channel_id", channel).get("title")
        if field in {"message_id", "root_message_id"}:
            row = _item(await sync.list_messages(channel), "message_id", ref)
            if not row:
                address = _exact(await sync.locate_message(channel, ref), "message_id", ref)
                thread_id = _exact(address, "channel_id", channel).get("thread_id")
                if isinstance(thread_id, str) and thread_id:
                    replies = await sync.list_thread_messages(channel, thread_id, limit=20)
                    row = _exact(_item(replies, "message_id", ref), "thread_id", thread_id)
            return _exact(row, "channel_id", channel).get("text_preview")
    if field == "file_id" or tool.name == "compare_files" and field in {"left", "right"}:
        return next((file.original_name for file in state.files if file.file_id == ref), None)
    return None


async def _workspace_targets(
    workspace: GoogleWorkspaceClient, state: ExecutionState, args: JsonObject, field: str,
) -> JsonObject:
    ref = args.get(field)
    if not isinstance(ref, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", ref):
        return {}
    # Use one metadata read per decision even when a specific tab is involved.
    try:
        async with asyncio.timeout(3):
            if field == "document_id":
                docs = await workspace.client(GoogleDocsClient, state, interactive=False)
                title = await docs.get_title(ref)
                return {field: title.strip()} if title and title.strip() and title.strip() != ref else {}
            sheets = await workspace.client(GoogleSheetsClient, state, interactive=False)
            meta = await sheets.get_metadata(ref)
            result: JsonObject = {field: meta.title} if meta.title.strip() and meta.title != ref else {}
            tab = args.get("sheet_id")
            if isinstance(tab, int) and not isinstance(tab, bool):
                for sheet in meta.sheets:
                    if sheet.sheet_id == tab:
                        result["sheet_id"] = sheet.title
                        break
            return result
    except (GoogleDocsClientError, GoogleSheetsApiError, httpx2.HTTPError, TimeoutError, ValueError):
        logger.info("tool.review_target_unavailable", field=field)
        return {}


async def review_targets(tool: ReviewSource, state: ExecutionState, args: JsonObject) -> JsonObject:
    if tool.parameters_model is None:
        return {}
    declared = tool.parameters_model.model_fields
    if tool.name.startswith(("sheets_", "gdocs_")) and (workspace := tool.bound_client(GoogleWorkspaceClient)):
        for key in ("document_id", "spreadsheet_id"):
            if key in declared:
                return await _workspace_targets(workspace, state, args, key)

    async def lookup(field: str, ref: str) -> tuple[str, str] | None:
        try:
            async with asyncio.timeout(3):
                title = await _caption(tool, state, args, field, ref)
        except (MailError, ServiceClientError, httpx2.HTTPError, TimeoutError, ValueError):
            logger.info("tool.review_target_unavailable", tool=tool.name, field=field)
            return None
        if not isinstance(title, str) or not title.strip() or title.strip() == ref:
            return None
        return field, title.strip()

    def reference(field: str, value: JsonValue) -> str | None:
        if field in _REF_FIELDS and isinstance(value, str):
            return value
        if tool.name == "compare_files" and field in {"left", "right"} and isinstance(value, dict):
            # Keep page ranges and other qualifiers visible if present.
            file_id = value.get("file_id")
            if len(value) == 1 and isinstance(file_id, str):
                return file_id
        return None

    direct = [(field, ref) for field, value in args.items()
              if field in declared and (ref := reference(field, value)) and ref.strip() == ref]
    group, fields = _NESTED.get(tool.name, ("", set()))
    nested = _nested_refs(args.get(group), fields) if group in declared else []
    attachments = args.get("attachment_file_ids")
    file_ids = [ref for ref in attachments if isinstance(ref, str) and ref] if (
        "attachment_file_ids" in declared and "file_id" in fields and isinstance(attachments, list)
        and 0 < len(attachments) <= 12
    ) else []
    keys = list(dict.fromkeys([*direct, *nested, *(("file_id", ref) for ref in file_ids)]))
    results = await asyncio.gather(*(lookup(field, ref) for field, ref in keys))
    targets: JsonObject = {}
    leaves: JsonObject = {}
    captions: dict[str, str] = {}
    for pair, entry in zip(keys, results, strict=True):
        if entry is None:
            continue
        key, title = entry
        if key == "file_id":
            captions[pair[1]] = title
        if pair in direct:
            targets[key] = title
        if pair in nested:
            leaves[f"{key}:{pair[1]}"] = title
    if leaves:
        targets[group] = leaves
    if file_ids and isinstance(attachments, list) and len(attachments) == len(file_ids):
        if all(ref in captions for ref in file_ids):
            targets["attachment_file_ids"] = "\n".join(captions[ref] for ref in file_ids)
    return targets
