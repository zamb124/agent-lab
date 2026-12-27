"""Публичные описания доменных операций. Клиенты привязывает владелец исполнения."""

from collections.abc import Container
from pathlib import Path
from time import time

from fastapi import HTTPException
from pydantic import TypeAdapter

from core.calendar.service import CalendarService
from core.capabilities.calendar_capabilities import CALENDAR
from core.capabilities.codegen import SandboxCodegenCapabilityArgs
from core.capabilities.commerce_capabilities import SHOP, STOCK
from core.capabilities.db_capabilities import DB
from core.capabilities.documents_capabilities import DOCUMENTS
from core.capabilities.domain import ConnectedMethod, ReviewedMethod
from core.capabilities.flows_capabilities import FLOWS, FlowClients
from core.capabilities.geo_capabilities import GEO
from core.capabilities.mail_capabilities import MAIL
from core.capabilities.models import (
    CapabilityCallResponse,
    CapabilityDefinition,
    DelegatedRead,
    ReadRoute,
)
from core.capabilities.networkle_capabilities import NETWORKLE
from core.capabilities.operations import CapabilityHandler
from core.capabilities.rag_capabilities import RAG
from core.capabilities.sync_capabilities import SYNC
from core.capabilities.tables_capabilities import TABLES
from core.capabilities.wiki_capabilities import WIKI
from core.capabilities.worktracker_capabilities import WORKTRACKER
from core.clients.a2a_client import A2AClient
from core.clients.datasource_client import DatasourceClient
from core.clients.documents_client import DocumentsClient
from core.clients.geo_client import GeoClient
from core.clients.mail_client import MailClient
from core.clients.networkle_client import NetworkleClient
from core.clients.rag_client import RagClient
from core.clients.service_client import ServiceClient
from core.clients.sync_client import SyncClient
from core.clients.wiki_client import WikiClient
from core.context.capability import capability_context, check_membership_revocation
from core.identity.mcp_access import McpAccess
from core.tracing import attributes as tracing_attr
from core.tracing.operation_span import traced_operation
from core.types import require_json_object

DOMAINS = (CALENDAR, NETWORKLE, DB, DOCUMENTS, FLOWS, MAIL, RAG, SYNC, TABLES, WIKI)
SERVICE_READS = (SHOP, STOCK, WORKTRACKER)
READ_DOMAINS = (*DOMAINS, GEO, *SERVICE_READS)


def read_definitions(*, public_only: bool = False) -> dict[str, CapabilityDefinition]:
    """Static schemas only. No clients, callables, granted targets or tenant records."""
    return {
        method.read_definition.require_tool_id(): method.read_definition
        for domain in READ_DOMAINS for method in domain
        if method.connected and (not public_only or method.public_schema)
    }


def read_kits() -> dict[str, tuple[CapabilityDefinition, ...]]:
    """One public selection for consent and documentation. No write permission in a preset."""
    reads = read_definitions(public_only=True)
    recall = reads["networkle_memory_recall"]
    search = reads["rag_search"]
    return {
        "project_handoff": (recall,),
        "contract_evidence": (search,),
        "contract_compare": (recall, search),
        "catalog_evidence": (reads["documents_catalog_rag_status"], reads["documents_find"]),
        "task_brief": (reads["worktracker_list"], reads["worktracker_get"], reads["calendar_list"]),
        "task_context": (reads["worktracker_get"], recall),
        "memory_sources": (reads["networkle_memory_catalog"], reads["networkle_memory_read"]),
        "knowledge_check": (reads["networkle_search_entities"], recall),
        "wiki_reference": (reads["wiki_search"], reads["wiki_get_markdown"]),
        "assistant_inspect": (reads["flows_list"], reads["flows_inspect"]),
        "store_availability": (reads["shop_offers"], reads["stock_availability"]),
        "pickup_route": (reads["shop_store"], reads["geo_suggest"], reads["geo_route"]),
        "decision_reply": (reads["wiki_get_markdown"], reads["sync_list_thread_messages"]),
        "meeting_brief": (reads["mail_get_thread"], reads["calendar_list"]),
        "document_memory": (reads["documents_list_catalog"], reads["documents_find"], recall),
        "policy_review": (
            reads["wiki_list_tree"], reads["wiki_get_page"], reads["wiki_get_markdown"], search,
        ),
        "inbox_triage": (
            reads["mail_list_bindings"], reads["mail_list_messages"], reads["mail_get_message"],
        ),
        "mail_commitments": (
            reads["mail_search_messages"], reads["mail_get_thread"], reads["worktracker_list"],
        ),
        "channel_brief": (
            reads["sync_list_channels"], reads["sync_list_messages"],
            reads["sync_list_threads"], reads["sync_list_thread_messages"],
        ),
        "warehouse_lookup": (reads["stock_warehouses"], reads["stock_availability"]),
    }


def read_kit_tools(available: Container[str] | None = None) -> dict[str, tuple[str, ...]]:
    """Project public read kits to MCP names, requiring every read in the current grant."""
    result: dict[str, tuple[str, ...]] = {}
    for key, kit in read_kits().items():
        names = tuple(item.require_tool_id() for item in kit)
        if names and (available is None or all(name in available for name in names)):
            result[key] = names
    return result


def connected_routes() -> dict[str, ReadRoute]:
    return {
        domain[key].definition.name: domain.read_route(key)
        for domain in READ_DOMAINS for key in domain.names if domain[key].connected
    }


async def invoke_connected(
    request: DelegatedRead, owner: str, access: McpAccess, method: ConnectedMethod,
) -> CapabilityCallResponse:
    """Recheck the live grant at the recipient and suppress results after revocation."""
    name = request.operation
    domain_name, _, operation = name.partition(".")
    domain = next((d for d in READ_DOMAINS if d.name == domain_name), None)
    if name != method.definition.name or domain is None or operation not in domain.names:
        raise HTTPException(status_code=403, detail="Unexpected read")
    route = domain.read_route(operation)
    if request.fingerprint != route.fingerprint or owner != route.owner:
        raise HTTPException(status_code=403, detail="Read route changed")

    async def authorize() -> str | None:
        try:
            grant = await access.grant_at(request.grant_key, request.issuer)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail="Connection unavailable") from exc
        if (
            request.expires <= time()
            or grant.company_id != request.company_id
            or grant.user_id != request.user_id
            or grant.namespace != request.namespace
            or grant.contracts.get(name) != route.fingerprint
        ):
            raise HTTPException(status_code=403, detail="Invalid read grant")
        return grant.targets.get(domain_name)

    target = await authorize()
    async with capability_context(request):
        if method.target and method.target.partition_field and not target:
            raise HTTPException(status_code=403, detail="A collection grant is required")
        scoped = method.restricted(target) if target is not None else method
        if scoped is None:
            raise HTTPException(status_code=403, detail="Read outside grant")
        async with traced_operation(
            "platform.capability.call", event_type="capability.call",
            operation_category="capability", resource_type="connection",
            resource_id=request.request_id,
            extra_attributes={tracing_attr.ATTR_CAPABILITY_NAME: name},
        ):
            result = await scoped.call(request.kwargs)
        await check_membership_revocation(request.user_id, request.company_id)
        if await authorize() != target:
            raise HTTPException(status_code=403, detail="Read grant changed")
        return CapabilityCallResponse(status="ok", result=result)


def runtime_definitions() -> list[CapabilityDefinition]:
    """Read native Sandbox contracts without booting any service."""
    path = Path(__file__).resolve().parents[2] / "apps/sandbox/runtime_capabilities.json"
    definitions = TypeAdapter(list[CapabilityDefinition]).validate_json(path.read_bytes())
    for definition in definitions:
        if definition.name == "sandbox.codegen":
            if definition.input_schema:
                raise ValueError("Codegen input must come from SandboxCodegenCapabilityArgs")
            definition.input_schema = require_json_object(
                SandboxCodegenCapabilityArgs.model_json_schema(), definition.name
            )
    return definitions


class PlatformDomains:
    """Общая привязка клиентов к методам для исполнения в контексте компании."""

    def __init__(
        self,
        *,
        service_client: ServiceClient,
        a2a_client: A2AClient,
        mail_client: MailClient,
        calendar_service: CalendarService,
        wiki_client: WikiClient,
        networkle_client: NetworkleClient,
        sync_client: SyncClient,
        rag_client: RagClient,
        documents_client: DocumentsClient,
        datasource_client: DatasourceClient,
    ) -> None:
        self.handlers: dict[str, CapabilityHandler] = {}
        self.connected: dict[str, ConnectedMethod] = {}
        self.reviewed: dict[str, ReviewedMethod] = {}
        FLOWS.bind(
            self.handlers, FlowClients(service_client, a2a_client),
            connected=self.connected, reviewed=self.reviewed,
        )
        MAIL.bind(self.handlers, mail_client, connected=self.connected, reviewed=self.reviewed)
        CALENDAR.bind(
            self.handlers, calendar_service, connected=self.connected, reviewed=self.reviewed
        )
        GEO.bind_reads(GeoClient(service_client), self.connected)
        for domain in SERVICE_READS:
            domain.bind_reads(service_client, self.connected)
        WIKI.bind(self.handlers, wiki_client, connected=self.connected, reviewed=self.reviewed)
        NETWORKLE.bind(self.handlers, networkle_client, connected=self.connected, reviewed=self.reviewed)
        SYNC.bind(self.handlers, sync_client, connected=self.connected, reviewed=self.reviewed)
        DOCUMENTS.bind(
            self.handlers, documents_client, connected=self.connected, reviewed=self.reviewed
        )
        RAG.bind(self.handlers, rag_client, connected=self.connected, reviewed=self.reviewed)
        DB.bind(self.handlers, datasource_client, connected=self.connected, reviewed=self.reviewed)
