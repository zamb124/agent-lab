"""Backfill CRM OpenFGA tuples from live crm_entities (grants dual-written at runtime)."""

from __future__ import annotations

import asyncio
import sys

from apps.crm.authz.tuples import (
    crm_entity_namespace_link,
    crm_entity_owner_tuple,
    crm_namespace_company_editor_tuple,
    crm_namespace_company_link,
    crm_namespace_company_viewer_tuple,
    crm_namespace_user_editor_tuple,
    crm_namespace_user_viewer_tuple,
)
from apps.crm.config import get_crm_settings
from apps.crm.di import CrmDi
from apps.crm.models.crm_entity import CRMEntity
from core.authz.backfill_limit import parse_backfill_limit
from core.authz.models import AuthzObject, AuthzSubject
from core.authz.service import AuthzService
from core.authz.types import AuthzRelation
from core.di import open_di
from core.di.kit import ProcessIdentity
from core.files.urls import resolve_files_route_segment
from core.logging import get_logger
from core.models.identity_models.contracts import NamespaceKind
from core.models.identity_models.namespace import Namespace

logger = get_logger(__name__)


async def _personal_namespaces_by_company() -> dict[tuple[str, str], str]:
    """Карта (company_id, name) → owner_user_id для всех personal namespaces."""
    rows = await Namespace.partial_company_rows_by_namespace_id_asc(limit=None)
    result: dict[tuple[str, str], str] = {}
    for row in rows:
        if row.kind != NamespaceKind.PERSONAL:
            continue
        if row.owner_user_id is None:
            continue
        result[(row.company_id, row.name)] = row.owner_user_id
    return result


async def _drop_legacy_company_tuples(
    authz: AuthzService, personal: dict[tuple[str, str], str]
) -> int:
    """Снимает company viewer/editor тюплы с crm_namespace personal пространств.

    Легаси owner-only hardening: до канона sync писал company-wide доступ на любой
    namespace. Удаляем только фактически присутствующие — идемпотентно при ре-ране.
    """
    dropped = 0
    for company_id, name in personal:
        obj = AuthzObject.crm_namespace(company_id, name)
        existing = await authz.list_tuples(obj)
        company_member_tuples = [
            item
            for item in existing
            if item.relation in (AuthzRelation.VIEWER, AuthzRelation.EDITOR)
            and item.subject == AuthzSubject.company_member(company_id)
        ]
        if company_member_tuples:
            await authz.delete(company_member_tuples)
            dropped += len(company_member_tuples)
    logger.info("crm.namespace.backfill.company_member_tuples_dropped", tuples=dropped)
    return dropped


async def _backfill_entities(authz: AuthzService, *, limit: int | None) -> int:
    if not authz.enabled:
        raise RuntimeError("openfga.enabled must be true for CRM authz backfill")

    written = 0
    personal = await _personal_namespaces_by_company()
    _ = await _drop_legacy_company_tuples(authz, personal)
    rows = await CRMEntity.ordered_by_created_at_asc()

    for row in rows:
        if limit is not None and written >= limit:
            break
        entity_id = row.entity_id
        company_id = row.company_id
        namespace = row.namespace
        user_id = row.user_id
        if entity_id == "":
            raise ValueError("backfill entity_id is required")
        if company_id == "":
            raise ValueError(f"backfill company_id is required: {entity_id}")
        if namespace == "":
            raise ValueError(f"backfill namespace is required: {entity_id}")
        if user_id == "":
            raise ValueError(f"backfill entity missing user_id: {entity_id}")
        owner = personal.get((company_id, namespace))
        if owner is not None:
            namespace_tuples = [
                crm_namespace_company_link(company_id, namespace),
                crm_namespace_user_viewer_tuple(company_id, namespace, owner),
                crm_namespace_user_editor_tuple(company_id, namespace, owner),
            ]
        else:
            namespace_tuples = [
                crm_namespace_company_link(company_id, namespace),
                crm_namespace_company_viewer_tuple(company_id, namespace),
                crm_namespace_company_editor_tuple(company_id, namespace),
            ]
        await authz.write(
            [
                *namespace_tuples,
                crm_entity_owner_tuple(entity_id, user_id),
                crm_entity_namespace_link(entity_id, company_id, namespace),
            ]
        )
        written += 1
    logger.info("crm.entity.backfill.complete.entities", entities=written)
    return written


async def backfill_crm_authz(*, limit: int | None = None) -> int:
    settings = get_crm_settings()
    if not settings.openfga.enabled:
        raise RuntimeError("openfga.enabled must be true for CRM authz backfill")
    async with open_di(
        CrmDi,
        settings=settings,
        identity=ProcessIdentity(
            service_name="crm",
            files_route_segment=resolve_files_route_segment("crm"),
        ),
        database="crm_url",
    ) as di:
        return await _backfill_entities(di.authz_service, limit=limit)


def main(argv: list[str] | None = None) -> int:
    limit = parse_backfill_limit("Backfill CRM OpenFGA tuples", argv)
    entities = asyncio.run(backfill_crm_authz(limit=limit))
    _ = sys.stdout.write(f"entities={entities}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
