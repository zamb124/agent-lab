"""
Таблицы CRM (одна таблица — один модуль) и контракты API.
"""

from apps.crm.models.access_request import AccessRequest
from apps.crm.models.api import (
    AIAnalyzeRequest,
    AIAnalyzeResponse,
    EntityCreate,
    EntityResponse,
    EntityTypeCreate,
    EntityTypeResponse,
    EntityUpdate,
    RelationshipCreate,
    RelationshipTypeCreate,
)
from apps.crm.models.catalog_revision import EntityTypeCatalogRevision
from apps.crm.models.company_mapping import CompanyMapping
from apps.crm.models.crm_entity import CRMEntity
from apps.crm.models.entity_type import EntityType
from apps.crm.models.memory_document import MemoryDocument
from apps.crm.models.memory_feed import MemoryFeed
from apps.crm.models.memory_policy import MemoryPolicy
from apps.crm.models.memory_release import MemoryRelease
from apps.crm.models.memory_source_day import MemorySourceDay
from apps.crm.models.namespace_template import NamespaceTemplate
from apps.crm.models.namespace_template_type import NamespaceTemplateType
from apps.crm.models.relationship import Relationship
from apps.crm.models.relationship_type import RelationshipType
from apps.crm.models.suggest import CRMSuggest
from apps.crm.models.task import CRMTask

__all__ = [
    "AccessRequest",
    "MemoryDocument",
    "MemoryFeed",
    "MemoryPolicy",
    "MemoryRelease",
    "MemorySourceDay",
    "CRMEntity",
    "CRMSuggest",
    "CRMTask",
    "CompanyMapping",
    "EntityType",
    "EntityTypeCatalogRevision",
    "NamespaceTemplate",
    "NamespaceTemplateType",
    "Relationship",
    "RelationshipType",
    "EntityCreate",
    "EntityUpdate",
    "EntityResponse",
    "EntityTypeCreate",
    "EntityTypeResponse",
    "RelationshipTypeCreate",
    "RelationshipCreate",
    "AIAnalyzeRequest",
    "AIAnalyzeResponse",
]
