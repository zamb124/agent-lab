"""Нормализация входа триггера и запуск flow через canonical ingress."""


from apps.flows.src.models import TriggerConfig, TriggerType
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.services.flow_ingress_service import FlowIngressService
from apps.flows.src.triggers.input_mapper import InputMapper
from core.context import get_context
from core.logging import get_logger
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.types import JsonObject, require_json_object
from core.utils.time import parse_instant

logger = get_logger(__name__)


class TriggerExecutor:
    """Преобразует trigger payload в user-like запуск canonical channel path."""

    def __init__(self, flow_ingress_service: FlowIngressService) -> None:
        self._flow_ingress_service: FlowIngressService = flow_ingress_service
        self._input_mapper: InputMapper = InputMapper()

    async def execute(
        self,
        flow_id: str,
        trigger: TriggerConfig,
        payload: JsonObject,
        user_id: str | None = None,
        metadata: JsonObject | None = None,
        task_id: str | None = None,
        context_id: str | None = None,
    ) -> JsonObject:
        """Применяет output_mapping и ставит execution через canonical channel preparation."""
        trigger_id = trigger.trigger_id
        trigger_type = trigger.type.value

        logger.info(
            "flows.executing.flow.trigger.flow_id.trigger",
            flow_id=flow_id,
            trigger=trigger_id,
            type_value=trigger_type,
        )

        mapped_data = self._input_mapper.map(trigger_id, payload, dict(trigger.output_mapping))
        content_raw = mapped_data["content"]
        if not isinstance(content_raw, str):
            raise TypeError("Trigger mapped content must be a string")
        triggers_data = require_json_object(mapped_data["triggers"], "trigger mapped data")

        effective_user_id = user_id or self._extract_user_id(trigger_type, payload)
        inbound_context = await self._inbound_context(
            flow_id=flow_id,
            trigger_type=trigger_type,
            effective_user_id=effective_user_id,
        )

        final_metadata: JsonObject = {
            "trigger_id": trigger_id,
            "trigger_type": trigger_type,
            "triggers": triggers_data,
        }
        for key, value in (metadata or {}).items():
            if key in {"branch", "trigger_id", "trigger_type", "triggers"}:
                raise ValueError(f"metadata key {key!r} is reserved for trigger ingress")
            final_metadata[key] = value

        channel_name = "telegram" if trigger_type == "telegram" else "a2a"
        scheduled_title: str | None = None
        if trigger.type == TriggerType.CRON:
            tick = payload.get("logical_tick_at")
            scheduled_title = trigger.name.strip()
            if isinstance(tick, str):
                scheduled_title += f" · {parse_instant(tick):%Y-%m-%d %H:%M}"
        task = await self._flow_ingress_service.start_text(
            flow_id=flow_id,
            context=inbound_context,
            content=content_raw,
            context_id=context_id,
            task_id=task_id,
            branch_id=trigger.branch_id,
            metadata=final_metadata,
            scheduled_title=scheduled_title,
            channel_name=channel_name,
        )

        logger.info("flows.trigger.started", task_id=task.id)
        return {
            "task_id": task.id,
            "session_id": f"{flow_id}:{task.context_id}",
            "context_id": task.context_id,
            "status": "started",
        }

    async def _inbound_context(
        self,
        *,
        flow_id: str,
        trigger_type: str,
        effective_user_id: str,
    ) -> Context:
        existing_context = get_context()
        if existing_context is not None and existing_context.active_company is not None:
            return existing_context.model_copy(
                update={
                    "flow_id": flow_id,
                    "channel": f"trigger:{trigger_type}",
                    "metadata": dict(existing_context.metadata or {}),
                }
            )

        flow_row = await FlowConfig.current_unscoped(flow_id)
        if flow_row is None:
            raise ValueError(f"Flow not found: {flow_id}")
        _flow_config, company_identifier = flow_row
        company = await Company.get(company_identifier)
        if company is None:
            company = await Company.by_subdomain(company_identifier)
        if company is None:
            raise ValueError(f"Company not found for trigger flow storage: {company_identifier}")

        user = await User.get(effective_user_id)
        if user is None:
            user = User(
                user_id=effective_user_id,
                name=f"Trigger:{trigger_type}",
                companies={company.company_id: ["member"]},
                active_company_id=company.company_id,
            )
        return Context(
            user=user,
            host=existing_context.host if existing_context is not None else "",
            session_id=(
                existing_context.session_id
                if existing_context is not None and existing_context.session_id
                else f"trigger:{trigger_type}"
            ),
            flow_id=flow_id,
            channel=f"trigger:{trigger_type}",
            language=existing_context.language if existing_context is not None else Language.RU,
            active_company=company,
            user_companies=[company],
            trace_id=existing_context.trace_id if existing_context is not None else None,
            metadata=dict(existing_context.metadata or {}) if existing_context is not None else {},
        )

    def _extract_user_id(self, trigger_type: str, payload: JsonObject) -> str:
        """Извлекает внешний user id из payload, если surface его предоставляет."""
        if trigger_type == "telegram":
            cq = payload.get("callback_query")
            if cq is not None:
                callback_query = require_json_object(cq, "telegram.callback_query")
                from_user_raw = callback_query.get("from")
                if from_user_raw is None:
                    raise ValueError("telegram.callback_query.from is required")
                from_user = require_json_object(from_user_raw, "telegram.callback_query.from")
                uid = from_user.get("id")
                if uid is not None:
                    return f"tg:{uid}"
            message_raw = payload.get("message")
            if message_raw is None:
                return f"trigger:{trigger_type}"
            message = require_json_object(message_raw, "telegram.message")
            from_user_raw = message.get("from")
            if from_user_raw is None:
                raise ValueError("telegram.message.from is required")
            from_user = require_json_object(from_user_raw, "telegram.message.from")
            user_id = from_user.get("id")
            if user_id is not None:
                return f"tg:{user_id}"

        if trigger_type == "email":
            from_addr = payload.get("from")
            if isinstance(from_addr, str) and from_addr:
                return f"email:{from_addr}"

        return f"trigger:{trigger_type}"


__all__ = ["TriggerExecutor"]
