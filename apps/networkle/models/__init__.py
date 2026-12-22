"""
Таблицы NetWorkle (одна таблица — один модуль) и контракты API.
"""

from apps.networkle.models.access_request import AccessRequest
from apps.networkle.models.api import (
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
from apps.networkle.models.catalog_revision import EntityTypeCatalogRevision
from apps.networkle.models.company_mapping import CompanyMapping
from apps.networkle.models.entity_type import EntityType
from apps.networkle.models.memory_document import MemoryDocument
from apps.networkle.models.memory_feed import MemoryFeed
from apps.networkle.models.memory_month import MemoryMonth
from apps.networkle.models.memory_policy import MemoryPolicy
from apps.networkle.models.memory_release import MemoryRelease
from apps.networkle.models.memory_source_day import MemorySourceDay
from apps.networkle.models.namespace_template import NamespaceTemplate
from apps.networkle.models.namespace_template_type import NamespaceTemplateType
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.models.relationship import Relationship
from apps.networkle.models.relationship_type import RelationshipType
from apps.networkle.models.suggest import NetworkleSuggest
from apps.networkle.models.task import NetworkleTask

__all__ = [
    "AccessRequest",
    "MemoryDocument",
    "MemoryFeed",
    "MemoryMonth",
    "MemoryPolicy",
    "MemoryRelease",
    "MemorySourceDay",
    "NetworkleEntity",
    "NetworkleSuggest",
    "NetworkleTask",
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
