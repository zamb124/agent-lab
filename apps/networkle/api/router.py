"""
Main router для NetWorkle API.

Чистая архитектура без версий.
"""

from fastapi import APIRouter

from apps.networkle.api.access_requests import router as access_requests_router
from apps.networkle.api.activity_tasks import router as activity_tasks_router
from apps.networkle.api.attachments import router as attachments_router
from apps.networkle.api.company import router as company_router
from apps.networkle.api.entities import router as entities_router
from apps.networkle.api.entity_types import router as entity_types_router
from apps.networkle.api.grants import router as grants_router
from apps.networkle.api.graph import router as graph_router
from apps.networkle.api.memory import router as memory_router
from apps.networkle.api.namespace_integrations import router as namespace_integrations_router
from apps.networkle.api.namespace_summary import router as namespace_summary_router
from apps.networkle.api.namespaces import router as namespaces_router
from apps.networkle.api.relationships import router as relationships_router
from apps.networkle.api.suggests import router as suggests_router
from apps.networkle.api.tasks import router as tasks_router

router = APIRouter()

router.include_router(entities_router)
router.include_router(company_router)
router.include_router(activity_tasks_router)
router.include_router(entity_types_router)
router.include_router(relationships_router)
router.include_router(attachments_router)
router.include_router(access_requests_router)
router.include_router(namespaces_router)
router.include_router(grants_router)
router.include_router(graph_router)
router.include_router(tasks_router)
router.include_router(memory_router)
router.include_router(namespace_summary_router)
router.include_router(namespace_integrations_router)
router.include_router(suggests_router)
