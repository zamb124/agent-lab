"""Сервис для CRUD шаблонов namespace и их применения."""

from typing import ClassVar

from apps.networkle.constants_graph import (
    ENTITY_TYPES_CLONED_INTO_NEW_NAMESPACE,
    ENTITY_TYPES_EXCLUDED_FROM_NAMESPACE_EDITABILITY_COUNTS,
    NOTE_ROOT_ENTITY_TYPE_ID,
    TASK_ROOT_ENTITY_TYPE_ID,
)
from apps.networkle.models.api import NamespaceEditabilityResponse
from apps.networkle.models.entity_type import EntityType
from apps.networkle.models.namespace_template import NamespaceTemplate
from apps.networkle.models.namespace_template_type import NamespaceTemplateType
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.services.company_init_service import CompanyInitService
from apps.networkle.system_templates import (
    NAMESPACE_TEMPLATE_CORE_NOTE_TASK,
    REQUIRED_NAMESPACE_TEMPLATE_TYPE_IDS,
)
from apps.networkle.tasks.task_names import NETWORKLE_GENERATE_NAMESPACE_SUGGESTS
from core.clients.scheduler_client import SchedulerClient
from core.config.models import DatabaseConfig
from core.context import get_context
from core.db.advisory_lock import session_advisory_lock
from core.errors.boundary import PlatformNotFoundError
from core.models.identity_models import Namespace, NamespaceNetworkleSettings
from core.namespace import NamespaceService
from core.scheduler.models import PlatformScheduleCreateRequest, PlatformScheduleType


class NamespaceTemplateService:
    _PAGE_LIMIT: ClassVar[int] = 200

    def __init__(
        self,
        namespace_service: NamespaceService,
        company_init_service: CompanyInitService,
        scheduler_client: SchedulerClient,
        database: DatabaseConfig,
    ) -> None:
        self._namespace_service: NamespaceService = namespace_service
        self._database: DatabaseConfig = database
        self._company_init_service: CompanyInitService = company_init_service
        self._scheduler_client: SchedulerClient = scheduler_client

    @staticmethod
    def _get_company_id() -> str:
        context = get_context()
        if context is None or context.active_company is None:
            raise ValueError("No active company in context")
        return context.active_company.company_id

    async def _load_company_types(self) -> list[EntityType]:
        return await EntityType.catalog_by_is_system_desc_and_type_id_asc()

    async def _ensure_template_db_core_note_task_rows(self, template_key: str) -> None:
        """Идемпотентно добавляет в шаблон строки note и task, если их ещё нет."""
        existing = await NamespaceTemplateType.list_for_template_by_type_id_asc(template_key)
        present = {t.type_id for t in existing}
        if REQUIRED_NAMESPACE_TEMPLATE_TYPE_IDS <= present:
            return
        for row in NAMESPACE_TEMPLATE_CORE_NOTE_TASK:
            tid = row["type_id"]
            if len(tid) == 0:
                raise ValueError("NAMESPACE_TEMPLATE_CORE_NOTE_TASK: type_id required")
            if tid in present:
                continue
            _ = await NamespaceTemplateType.upsert_by_template_key_and_type_id(
                NamespaceTemplateType.from_seed(template_key, row)
            )
        final_ids = {
            t.type_id
            for t in await NamespaceTemplateType.list_for_template_by_type_id_asc(template_key)
        }
        missing = REQUIRED_NAMESPACE_TEMPLATE_TYPE_IDS - final_ids
        if missing:
            raise ValueError(
                f"Namespace template must contain note and task types; missing: {', '.join(sorted(missing))}"
            )

    async def ensure_core_namespace_types_linked_to_namespace(self, namespace_name: str) -> None:
        """
        Гарантирует типы note и task в namespace: при отсутствии строки — копия из default.
        """
        name = namespace_name.strip()
        if not name:
            raise ValueError("namespace_name is required")
        company_id = self._get_company_id()
        for tid in (NOTE_ROOT_ENTITY_TYPE_ID, TASK_ROOT_ENTITY_TYPE_ID):
            row = await EntityType.by_company_namespace_and_type_id(
                company_id=company_id,
                namespace=name,
                type_id=tid,
            )
            if row is not None:
                continue
            _ = await EntityType.ensure_in_namespace(
                tid,
                source_namespace="default",
                target_namespace=name,
                company_id=company_id,
            )

    @staticmethod
    def _type_from_template(
        item: NamespaceTemplateType, company_id: str, namespace_name: str
    ) -> EntityType:
        return EntityType(
            type_id=item.type_id,
            company_id=company_id,
            namespace=namespace_name,
            parent_type_id=item.parent_type_id,
            name=item.name,
            description=item.description,
            prompt=item.prompt,
            required_fields=item.required_fields,
            optional_fields=item.optional_fields,
            icon=item.icon,
            color=item.color,
            is_system=False,
            is_event=item.is_event,
            check_duplicates=item.check_duplicates,
            weight_coefficient=item.weight_coefficient,
            is_context_anchor=item.is_context_anchor,
            is_voice_target=item.is_voice_target,
        )

    async def ensure_memory_types_in_namespace(self, namespace_name: str) -> None:
        """Дополняет личную память даже до создания первого банка в компании."""
        name = namespace_name.strip()
        if not name:
            raise ValueError("namespace_name is required")
        await self._ensure_namespace_types(
            self._get_company_id(), name, ["fact", "observation", "mental_model"],
            template_id="agent_memory",
        )

    async def _ensure_namespace_types(
        self,
        company_id: str,
        namespace: str,
        type_ids: list[str],
        *,
        template_id: str | None = None,
    ) -> None:
        if not type_ids:
            return
        existing = await EntityType.list_by_type_ids_unordered(
            company_id, namespace=namespace, type_ids=type_ids
        )
        missing = set(type_ids) - {row.type_id for row in existing}
        if not missing:
            return

        copies: dict[str, EntityType] = {}
        for source in await self._load_company_types():
            if source.company_id != company_id or source.type_id not in missing:
                continue
            if source.type_id not in copies:
                copies[source.type_id] = EntityType.copy_into_namespace(source, namespace)

        if template_id is not None and missing - copies.keys():
            template = await NamespaceTemplate.by_template_id(company_id, template_id)
            if template is not None:
                definitions = await NamespaceTemplateType.list_for_template_by_type_id_asc(
                    template.template_key
                )
                for item in definitions:
                    if item.type_id in missing and item.type_id not in copies:
                        copies[item.type_id] = self._type_from_template(item, company_id, namespace)

        unavailable = sorted(missing - copies.keys())
        if unavailable:
            raise PlatformNotFoundError(
                f"Missing entity types in company catalog: {', '.join(unavailable)}",
                error_code="not_found",
            )
        for tid in sorted(missing):
            _ = await EntityType.create_if_missing(copies[tid])

    async def expanded_allowed_type_ids_for_namespace_update(
        self, allowed_type_ids: list[str]
    ) -> set[str]:
        """Множество типов при сохранении списка разрешённых (корни note и task не снимаются)."""
        return set(allowed_type_ids) | {NOTE_ROOT_ENTITY_TYPE_ID, TASK_ROOT_ENTITY_TYPE_ID}

    async def create_namespace_from_template(
        self,
        namespace_name: str,
        namespace_description: str | None,
        template_id: str,
        *,
        index_namespace_entity: bool = True,
    ) -> Namespace:
        company_id = self._get_company_id()

        existing_namespace = await self._namespace_service.get(namespace_name)
        if existing_namespace:
            raise ValueError(f"Namespace {namespace_name} already exists")

        template = await NamespaceTemplate.by_template_id(company_id, template_id)
        if template is None:
            raise ValueError(f"Template {template_id} not found")

        await self._ensure_template_db_core_note_task_rows(template.template_key)

        template_types = await NamespaceTemplateType.list_for_template_by_type_id_asc(
            template.template_key
        )
        if not template_types:
            raise ValueError(f"Template {template_id} has no types")

        template_type_ids = {item.type_id for item in template_types}
        platform_type_ids = [
            type_id
            for type_id in sorted(ENTITY_TYPES_CLONED_INTO_NEW_NAMESPACE)
            if type_id not in template_type_ids
        ]
        platform_sources: list[EntityType] = []
        if platform_type_ids:
            platform_sources = await EntityType.list_by_type_ids_unordered(
                company_id,
                namespace="default",
                type_ids=platform_type_ids,
            )
            found = {row.type_id for row in platform_sources}
            absent = [type_id for type_id in platform_type_ids if type_id not in found]
            if absent:
                raise ValueError(f"EntityType {absent[0]!r} not found in namespace 'default'")

        template_networkle_settings: NamespaceNetworkleSettings | None = None
        raw_tpl_networkle = template.networkle_settings
        if raw_tpl_networkle is not None and len(raw_tpl_networkle) > 0:
            template_networkle_settings = NamespaceNetworkleSettings.model_validate(raw_tpl_networkle)
        namespace = await self._namespace_service.create(
            name=namespace_name,
            description=namespace_description,
            is_default=False,
            networkle_settings=template_networkle_settings,
        )

        platform_copies = [
            EntityType.copy_into_namespace(source, namespace_name) for source in platform_sources
        ]

        await EntityType.create_many(
            [
                self._type_from_template(item, company_id, namespace_name)
                for item in template_types
            ]
            + platform_copies
        )

        if not REQUIRED_NAMESPACE_TEMPLATE_TYPE_IDS <= template_type_ids:
            await self.ensure_core_namespace_types_linked_to_namespace(namespace_name)

        _ = await self._company_init_service.ensure_namespace_entity(
            company_id,
            namespace_name,
            index=index_namespace_entity,
        )

        return namespace

    async def ensure_namespace_from_template(
        self,
        namespace_name: str,
        namespace_description: str | None,
        template_id: str,
        *,
        index_namespace_entity: bool = True,
    ) -> Namespace:
        existing_namespace = await self._namespace_service.get(namespace_name)
        if existing_namespace is not None:
            return existing_namespace
        company_id = self._get_company_id()
        async with session_advisory_lock(
            self._database.shared_url,
            "networkle-namespace-template-ensure",
            f"{company_id}:{namespace_name}",
            wait_timeout=30.0,
        ):
            existing_namespace = await self._namespace_service.get(namespace_name)
            if existing_namespace is not None:
                return existing_namespace
            return await self.create_namespace_from_template(
                namespace_name,
                namespace_description,
                template_id,
                index_namespace_entity=index_namespace_entity,
            )

    async def get_namespace_editability(self, namespace_name: str) -> NamespaceEditabilityResponse:
        types_here = await EntityType.catalog_by_is_system_desc_and_type_id_asc(
            namespace=namespace_name
        )
        current_allowed_type_ids = sorted({t.type_id for t in types_here})

        type_ids_elsewhere: set[str] = set()
        for row in await self._load_company_types():
            if row.namespace != namespace_name:
                type_ids_elsewhere.add(row.type_id)
        addable_type_ids = sorted(type_ids_elsewhere - set(current_allowed_type_ids))

        entity_count = await NetworkleEntity.count_for_namespace(
            namespace_name,
            exclude_entity_types=ENTITY_TYPES_EXCLUDED_FROM_NAMESPACE_EDITABILITY_COUNTS,
        )
        used_type_ids = await NetworkleEntity.list_entity_type_ids_for_namespace(
            namespace_name,
            exclude_entity_types=ENTITY_TYPES_EXCLUDED_FROM_NAMESPACE_EDITABILITY_COUNTS,
        )
        used_type_ids_set = set(used_type_ids)

        locked_type_ids = sorted(used_type_ids_set)
        removable_type_ids = sorted(
            tid for tid in current_allowed_type_ids if tid not in used_type_ids_set
        )

        has_entities = entity_count > 0

        return NamespaceEditabilityResponse(
            namespace=namespace_name,
            has_entities=has_entities,
            entity_count=entity_count,
            used_type_ids=sorted(used_type_ids_set),
            current_allowed_type_ids=current_allowed_type_ids,
            can_update_allowed_types=not has_entities,
            can_add_types=True,
            locked_type_ids=locked_type_ids,
            removable_type_ids=removable_type_ids,
            all_namespaces_type_ids=addable_type_ids,
            lock_reason=None,
        )

    async def update_existing_namespace(
        self,
        namespace_name: str,
        description_is_set: bool,
        description: str | None,
        allowed_type_ids: list[str] | None,
    ) -> Namespace:
        namespace = await self._namespace_service.get(namespace_name)
        if namespace is None:
            raise RuntimeError(f"Namespace {namespace_name} not found")

        company_id = self._get_company_id()

        if allowed_type_ids is not None:
            editability = await self.get_namespace_editability(namespace_name)
            locked_type_ids = set(editability.locked_type_ids)
            requested_set = await self.expanded_allowed_type_ids_for_namespace_update(
                allowed_type_ids
            )
            missing_locked = locked_type_ids - requested_set
            if missing_locked:
                raise ValueError(
                    f"Cannot remove types that still have entities: {', '.join(sorted(missing_locked))}"
                )

            current_allowed_type_ids = set(editability.current_allowed_type_ids)
            if requested_set != current_allowed_type_ids:
                await self._ensure_namespace_types(
                    company_id, namespace_name, sorted(requested_set - current_allowed_type_ids)
                )
                for type_id in sorted(current_allowed_type_ids - requested_set):
                    if type_id in {
                        NOTE_ROOT_ENTITY_TYPE_ID,
                        TASK_ROOT_ENTITY_TYPE_ID,
                    }:
                        continue
                    _ = await EntityType.delete_by_company_namespace_and_type_id(
                        type_id,
                        namespace=namespace_name,
                        company_id=company_id,
                    )

        if description_is_set:
            namespace.description = description
            _ = await self._namespace_service.save(namespace)

        return namespace

    async def apply_namespace_networkle_settings(
        self,
        namespace_name: str,
        incoming: NamespaceNetworkleSettings,
    ) -> Namespace:
        ns = await self._namespace_service.get(namespace_name)
        if ns is None:
            raise PlatformNotFoundError(
                f"Namespace {namespace_name} not found", error_code="not_found"
            )
        prev = ns.networkle_settings or NamespaceNetworkleSettings()
        data = prev.model_dump()
        for field_name in incoming.model_fields_set:
            data[field_name] = getattr(incoming, field_name)
        merged_settings = NamespaceNetworkleSettings.model_validate(data)
        if "suggests" in incoming.model_fields_set:
            if prev.suggests.schedule_task_id:
                _ = await self._scheduler_client.cancel_schedule(prev.suggests.schedule_task_id)
            merged_settings.suggests.schedule_task_id = None
            if merged_settings.suggests.enabled:
                created = await self._scheduler_client.create_schedule(
                    PlatformScheduleCreateRequest(
                        target_service="networkle",
                        task_name=NETWORKLE_GENERATE_NAMESPACE_SUGGESTS.name,
                        queue_name="networkle",
                        schedule_type=PlatformScheduleType.CRON,
                        cron=merged_settings.suggests.cron,
                        payload={"company_id": ns.company_id, "namespace": namespace_name},
                    )
                )
                merged_settings.suggests.schedule_task_id = created.schedule_task_id
        ns.networkle_settings = merged_settings
        return await self._namespace_service.save(ns)
