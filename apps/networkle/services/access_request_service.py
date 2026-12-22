"""
Сервис для cross-company копирования через AccessRequests.
"""

import uuid

from apps.networkle.models.access_request import AccessRequest
from apps.networkle.models.networkle_entity import (
    NetworkleEntity,
    entity_namespace,
    index_networkle_entity,
)
from apps.networkle.models.relationship import Relationship
from apps.networkle.services.networkle_entity_access_service import NetworkleEntityAccessService
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.authz.types import AuthzRelation, AuthzSubjectKind
from core.errors.boundary import PlatformConflictError, PlatformNotFoundError
from core.logging import get_logger
from core.models.identity_models import User
from core.rag import BaseRAGProvider
from core.scopes import (
    artifact_scope_from_attributes,
    artifact_scope_is_protected,
    strip_scope_stamp_attributes,
)
from core.types import JsonObject
from core.utils.time import utcnow
from core.websocket.publisher import Notification, NotificationType, notify_user

logger = get_logger(__name__)


def _require_shareable_entity(entity: NetworkleEntity) -> None:
    """Cross-company копирование защищённого штампом факта семантически не определено.

    user/session-scope факт привязан к человеку или сессии исходной компании:
    копия в чужой компании была бы невидима всем её членам навсегда (zombie),
    а снятие штампа при копировании — молчаливой деclassification приватного
    факта. Единственный честный путь шаринга — владелец осознанно re-scope'ит
    факт в agent до заявки; тогда копия наследует уже публичную внутри компании
    форму.
    """
    stamp = artifact_scope_from_attributes(entity.attributes or {})
    if stamp is not None and artifact_scope_is_protected(stamp):
        raise ValueError(
            "scoped private fact cannot be copied cross-company: the owner may re-scope it to agent scope first"
        )


def _is_protected_entity(entity: NetworkleEntity) -> bool:
    stamp = artifact_scope_from_attributes(entity.attributes or {})
    return stamp is not None and artifact_scope_is_protected(stamp)


class AccessRequestService:
    """Управление запросами доступа между компаниями"""

    def __init__(
        self,
        rag: BaseRAGProvider,
        authz: AuthzService,
        entity_access: NetworkleEntityAccessService,
    ) -> None:
        self._rag: BaseRAGProvider = rag
        self._authz: AuthzService = authz
        self._entity_access: NetworkleEntityAccessService = entity_access

    async def _require_can_share_entity(self, entity_id: str, user_id: str) -> None:
        await self._authz.require_can_share(
            AuthzObject.networkle_entity(entity_id), user_id=user_id
        )

    async def _notify_can_share_holders(
        self,
        *,
        entity: NetworkleEntity,
        access_request: AccessRequest,
        requester_user_id: str,
        requester_company_id: str,
    ) -> None:
        holders = await self._authz.list_users(
            AuthzObject.networkle_entity(entity.entity_id),
            AuthzRelation.CAN_SHARE,
        )
        notified: set[str] = set()
        for subject in holders:
            if subject.kind is not AuthzSubjectKind.USER:
                continue
            if subject.value in notified:
                continue
            notified.add(subject.value)
            await notify_user(
                user_id=subject.value,
                notification=Notification(
                    type=NotificationType.ACCESS_REQUEST,
                    title="Новый запрос доступа",
                    message=(
                        f"Запрос доступа к '{entity.name}' "
                        f"от пользователя {requester_user_id}"
                    ),
                    service="networkle",
                    priority="high",
                    action_url=(
                        f"/networkle/access-requests/{access_request.access_request_id}"
                    ),
                    data={
                        "access_request_id": access_request.access_request_id,
                        "entity_id": entity.entity_id,
                        "entity_name": entity.name,
                        "requester_id": requester_user_id,
                        "requester_company_id": requester_company_id,
                    },
                ),
            )

    async def create_access_request(
        self,
        entity_id: str,
        requester_user_id: str,
        requester_company_id: str,
        message: str | None = None,
        include_dependencies: bool = False,
        max_depth: int = 1,
    ) -> AccessRequest:
        """Запрос доступа к entity (внутри компании или cross-company)"""

        # Получаем entity
        entity = await NetworkleEntity.get(entity_id)
        if not entity:
            raise PlatformNotFoundError("Entity not found", error_code='not_found')
        _require_shareable_entity(entity)

        # Создаем запрос
        access_request = AccessRequest(
            access_request_id=str(uuid.uuid4()),
            company_id=entity.company_id,  # Компания владельца
            requester_id=requester_user_id,
            requester_company_id=requester_company_id,
            owner_id=entity.user_id,
            resource_type="entity",
            resource_id=entity_id,
            message=message,
            status="pending",
            include_dependencies=include_dependencies,
            max_depth=max_depth,
            created_at=utcnow(),
            updated_at=utcnow(),
        )

        access_request = await AccessRequest.create(access_request)
        logger.info(
            "networkle.access_request.created",
            access_request_id=access_request.access_request_id,
            entity_id=entity_id,
        )

        await self._notify_can_share_holders(
            entity=entity,
            access_request=access_request,
            requester_user_id=requester_user_id,
            requester_company_id=requester_company_id,
        )

        return access_request

    async def approve_access_request(
        self,
        access_request_id: str,
        owner_user_id: str,
    ) -> AccessRequest:
        """Одобрить = скопировать entity в компанию запросившего"""

        access_request = await AccessRequest.get(access_request_id)
        if access_request is None:
            raise PlatformNotFoundError("Request not found", error_code='not_found')

        await self._require_can_share_entity(access_request.resource_id, owner_user_id)

        if access_request.status != "pending":
            raise PlatformConflictError(f"Request already {access_request.status}", error_code='conflict')

        original = await NetworkleEntity.get(access_request.resource_id)
        if not original:
            raise PlatformNotFoundError("Original entity not found", error_code='not_found')
        # Заявка могла быть создана до простановки штампа — guard обязателен и здесь.
        _require_shareable_entity(original)

        # Копируем entity
        if access_request.include_dependencies:
            # Полное копирование с relationships
            copy = await self._copy_with_dependencies(
                original=original,
                target_company_id=access_request.requester_company_id,
                target_user_id=access_request.requester_id,
                max_depth=access_request.max_depth,
            )
        else:
            # Поверхностное копирование с metadata
            copy = await self._copy_shallow(
                original=original,
                target_company_id=access_request.requester_company_id,
                target_user_id=access_request.requester_id,
            )

        # Обновляем запрос
        access_request.status = "approved"
        access_request.created_entity_id = copy.entity_id
        access_request.updated_at = utcnow()
        access_request = await access_request.save(using="networkle")

        logger.info(
            "networkle.access_request.approved",
            access_request_id=access_request_id,
            entity_id=copy.entity_id,
        )

        # Уведомление запросившему об одобрении
        await notify_user(
            user_id=access_request.requester_id,
            notification=Notification(
                type=NotificationType.ACCESS_REQUEST,
                title="Запрос доступа одобрен",
                message=f"Ваш запрос доступа к '{original.name}' был одобрен",
                service="networkle",
                priority="normal",
                action_url=f"/networkle/entities/{copy.entity_id}",
                data={
                    "access_request_id": access_request.access_request_id,
                    "entity_id": copy.entity_id,
                    "original_entity_id": original.entity_id,
                    "status": "approved",
                },
            ),
        )

        return access_request

    async def _copy_shallow(
        self,
        original: NetworkleEntity,
        target_company_id: str,
        target_user_id: str,
    ) -> NetworkleEntity:
        """Поверхностное копирование — entity и metadata relationships"""

        # Получаем relationships оригинала
        relationships = await Relationship.list_touching_in_company_unordered(
            original.entity_id,
            original.company_id,
        )

        # Преобразуем в metadata (без ID, только имена)
        external_rels: list[JsonObject] = []
        for rel in relationships:
            target_entity = await NetworkleEntity.get(rel.target_entity_id)
            if not target_entity:
                continue
            # Защищённый сосед не упоминается даже именем: metadata текстом —
            # тот же cross-company канал, что и копия, утечка имени приватного
            # факта эквивалентна утечке факта о его существовании.
            if _is_protected_entity(target_entity):
                continue
            external_rels.append(
                {
                    "type": rel.relationship_type,
                    "direction": "outgoing",
                    "target_name": target_entity.name,
                    "target_type": target_entity.entity_type,
                    # НЕТ target_entity_id - это другая компания!
                }
            )

        # Копия — новый артефакт целевой компании: штамп оригинала не наследуется
        # (см. strip_scope_stamp_attributes). Корень гарантированно не protected —
        # guard на create/approve, так что strip не снимает чью-либо защиту.
        copy_attributes = strip_scope_stamp_attributes(original.attributes or {})
        if external_rels:
            copy_attributes["external_relationships"] = external_rels

        copy = NetworkleEntity(
            entity_id=str(uuid.uuid4()),
            company_id=target_company_id,
            namespace="default",
            entity_type=original.entity_type,
            entity_subtype=original.entity_subtype,
            name=original.name,
            description=original.description,
            status=original.status,
            tags=list(original.tags) if original.tags else [],
            attributes=copy_attributes,
            note_date=original.note_date,
            attachment_ids=[],
            source_entity_id=original.entity_id,
            source_company_id=original.company_id,
            user_id=target_user_id,
            relevance=original.relevance,
        )

        copy = await NetworkleEntity.create(copy)
        await index_networkle_entity(self._rag, copy, replace=False)
        try:
            await self._entity_access.sync_entity_created(copy)
        except Exception:
            removed = await NetworkleEntity.delete_returning(copy.entity_id)
            if removed is not None:
                _ = await self._rag.delete_document(entity_namespace(removed), removed.entity_id)
            raise
        logger.info("networkle.access.copy_created", entity_id=copy.entity_id, source_entity_id=original.entity_id)

        return copy

    async def _copy_with_dependencies(
        self,
        original: NetworkleEntity,
        target_company_id: str,
        target_user_id: str,
        max_depth: int,
        _current_depth: int = 0,
        _copied_map: dict[str, str] | None = None,
    ) -> NetworkleEntity:
        """Полное копирование — рекурсивное копирование с relationships"""

        if _copied_map is None:
            _copied_map = {}  # original_id -> copy_id

        # Ограничение глубины
        if _current_depth >= max_depth:
            return await self._copy_shallow(original, target_company_id, target_user_id)

        copy = NetworkleEntity(
            entity_id=str(uuid.uuid4()),
            company_id=target_company_id,
            namespace="default",
            entity_type=original.entity_type,
            entity_subtype=original.entity_subtype,
            name=original.name,
            description=original.description,
            status=original.status,
            tags=list(original.tags) if original.tags else [],
            attributes=strip_scope_stamp_attributes(original.attributes or {}),
            note_date=original.note_date,
            attachment_ids=[],
            source_entity_id=original.entity_id,
            source_company_id=original.company_id,
            user_id=target_user_id,
            relevance=original.relevance,
        )

        copy = await NetworkleEntity.create(copy)
        await index_networkle_entity(self._rag, copy, replace=False)
        try:
            await self._entity_access.sync_entity_created(copy)
        except Exception:
            removed = await NetworkleEntity.delete_returning(copy.entity_id)
            if removed is not None:
                _ = await self._rag.delete_document(entity_namespace(removed), removed.entity_id)
            raise
        _copied_map[original.entity_id] = copy.entity_id

        # Получаем relationships
        relationships = await Relationship.list_touching_in_company_unordered(
            original.entity_id,
            original.company_id,
        )

        # Рекурсивно копируем связанные entities
        for rel in relationships:
            target_entity = await NetworkleEntity.get(rel.target_entity_id)
            if not target_entity:
                continue
            # Защищённый узел не пересекает границу компании ни копией, ни ребром:
            # dependency-копирование переносит то, что шарибельно, а приватное
            # остаётся у владельца — иначе zombie-копия, невидимая target-компании.
            if _is_protected_entity(target_entity):
                continue

            # Если уже скопирована - используем существующую
            if rel.target_entity_id in _copied_map:
                target_copy_id = _copied_map[rel.target_entity_id]
            else:
                # Рекурсия
                target_copy = await self._copy_with_dependencies(
                    original=target_entity,
                    target_company_id=target_company_id,
                    target_user_id=target_user_id,
                    max_depth=max_depth,
                    _current_depth=_current_depth + 1,
                    _copied_map=_copied_map,
                )
                target_copy_id = target_copy.entity_id

            # Создаем relationship в новой компании

            copied_rel = Relationship(
                relationship_id=str(uuid.uuid4()),
                company_id=copy.company_id,
                namespace=rel.namespace,
                source_entity_id=copy.entity_id,
                target_entity_id=target_copy_id,
                relationship_type=rel.relationship_type,
                weight=rel.weight,
                confidence=rel.confidence,
                attributes=rel.attributes,
            )
            _ = await Relationship.create(copied_rel)

        logger.info(
            "networkle.entity.deep_copy_created",
            entity_id=copy.entity_id,
            source_entity_id=original.entity_id,
            depth=_current_depth,
        )

        return copy

    async def reject_access_request(
        self,
        access_request_id: str,
        owner_user_id: str,
        reason: str | None = None,
    ) -> AccessRequest:
        """Отклонить запрос"""

        access_request = await AccessRequest.get(access_request_id)
        if access_request is None:
            raise PlatformNotFoundError("Request not found", error_code='not_found')

        await self._require_can_share_entity(access_request.resource_id, owner_user_id)

        access_request.status = "rejected"
        access_request.updated_at = utcnow()
        access_request = await access_request.save(using="networkle")

        logger.info("networkle.access.rejected", access_request_id=access_request_id, owner_user_id=owner_user_id)

        # Уведомление запросившему об отклонении
        entity = await NetworkleEntity.get(access_request.resource_id)
        if entity is None:
            raise PlatformNotFoundError("Original entity not found", error_code='not_found')
        entity_name = entity.name

        await notify_user(
            user_id=access_request.requester_id,
            notification=Notification(
                type=NotificationType.ACCESS_REQUEST,
                title="Запрос доступа отклонен",
                message=f"Ваш запрос доступа к '{entity_name}' был отклонен",
                service="networkle",
                priority="low",
                data={
                    "access_request_id": access_request.access_request_id,
                    "entity_id": access_request.resource_id,
                    "status": "rejected",
                    "reason": reason,
                },
            ),
        )

        return access_request

    async def list_access_requests_by_created_at_desc(
        self,
        company_id: str,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[AccessRequest]:
        """Заявки компании, ORDER BY created_at DESC, окно limit и offset. status None не фильтрует."""
        rows = await AccessRequest.list_by_status_created_at_desc(
            company_id, status, limit=limit, offset=offset
        )
        entities = await NetworkleEntity.get_many(
            [row.resource_id for row in rows if row.resource_type == "entity"]
        )
        requesters = await User.get_many([row.requester_id for row in rows])
        for row in rows:
            entity = entities.get(row.resource_id)
            row.resource_title = entity.name if entity is not None else None
            requester = requesters.get(row.requester_id)
            row.requester_name = requester.name if requester is not None else None
        return rows

    async def count_access_requests(
        self,
        company_id: str,
        status: str | None = None,
    ) -> int:
        return await AccessRequest.count_by_status(company_id, status)
