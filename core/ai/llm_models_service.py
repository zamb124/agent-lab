"""Persistence and scheduling service for the canonical AI model catalog."""

import asyncio
from datetime import datetime, timezone

from core.ai.adapters import AIProviderAdapter, create_model_catalog_adapter_registry
from core.ai.company_settings import (
    CUSTOM_PROVIDER_REF_PREFIX,
    CompanyAIProviders,
    CompanyCustomOpenAICompatibleProvider,
)
from core.ai.free_pool import PlatformFreeModelsCache
from core.ai.models import AIModelRecord
from core.ai.providers import (
    LINNEX_LLM_PROVIDER,
    OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS,
    PROVIDER_LITSERVE,
    AICapability,
    platform_provider_specs_for_capability,
)
from core.ai.task_names import TASK_REFRESH_PLATFORM_FREE_MODELS, TASK_SYNC_LLM_MODELS
from core.clients.scheduler_client import SchedulerClient
from core.config.base import BaseSettings
from core.context import require_active_company
from core.logging import get_logger
from core.scheduler.models import (
    PlatformScheduleCreateRequest,
    PlatformScheduledTask,
    PlatformScheduleFilter,
    PlatformScheduleType,
    ScheduledTaskStatus,
)
from core.types import JsonObject

logger = get_logger(__name__)

_LLM_SYNC_TARGET_SERVICE = "flows"
_LLM_SYNC_QUEUE_NAME = TASK_SYNC_LLM_MODELS.queue
_LLM_SYNC_PAYLOAD_MARKER = "llm_models_background_sync"
_PLATFORM_FREE_MODELS_PAYLOAD_MARKER = "platform_free_models_background_sync"


def _catalog_model_value(entry: str | JsonObject) -> str:
    """Id модели элемента каталога: строка провайдера или ``value`` опции ``linnex_llm``."""
    if isinstance(entry, str):
        return entry
    value = entry.get("value")
    if not isinstance(value, str) or not value:
        raise ValueError("LLM catalog entry must carry a non-empty string value")
    return value


class LLMModelsService:
    """Scheduler-facing orchestration for the shared ``core.ai`` model catalog."""

    def __init__(
        self,
        scheduler_client: SchedulerClient,
        free_models: PlatformFreeModelsCache,
        settings: BaseSettings,
    ) -> None:
        self._scheduler_client: SchedulerClient = scheduler_client
        self._free_models: PlatformFreeModelsCache = free_models
        self._settings: BaseSettings = settings
        self._sync_schedule_task_id: str | None = None
        self._platform_free_schedule_task_id: str | None = None
        self._sync_interval_seconds: int = 60

    def _registry(self):
        return create_model_catalog_adapter_registry(self._settings)

    def _provider_is_configured(self, provider: str) -> bool:
        registry = self._registry()
        if not registry.has(provider):
            return False
        return registry.get(provider).is_configured()

    def _adapter(self, provider: str) -> AIProviderAdapter:
        normalized_provider = provider.strip()
        registry = self._registry()
        if not registry.has(normalized_provider):
            raise ValueError(f"Unknown provider: {provider}")
        return registry.get(normalized_provider)

    async def fetch_models_by_provider(self, provider: str) -> list[str]:
        """Fetch provider model ids from canonical ``core.ai`` model discovery."""
        records = await self._adapter(provider).list_models(probe_embeddings=False)
        return [record.model_id for record in records]

    async def fetch_model_records_by_provider(self, provider: str) -> list[AIModelRecord]:
        """Fetch full provider model records from dynamic discovery and probes."""
        return await self._adapter(provider).list_models(probe_embeddings=True)

    async def discover_model_records_by_provider(self, provider: str) -> list[AIModelRecord]:
        """Fetch provider catalog without inference endpoint probes."""
        return await self._adapter(provider).list_models(probe_embeddings=False)

    async def probe_embedding_dimension(self, provider: str, model_id: str) -> int | None:
        """Public live probe for verified embedding model metadata."""
        return await self._adapter(provider).probe_embedding_dimension(model_id)

    def storage_dimension_for_embedding(self, native_dimension: int | None) -> int | None:
        """Project native embedding dimension to the current pgvector storage dimension."""
        if native_dimension is None:
            return None
        storage_dimension = self._settings.rag.embedding.api.dimension
        if native_dimension == storage_dimension:
            return storage_dimension
        return None

    async def fetch_models(self) -> list[str]:
        """Fetch models from the configured default provider."""
        return await self.fetch_models_by_provider(self._settings.llm.provider)

    async def sync_models_by_provider(self, provider: str) -> int:
        """Sync model records from one provider into the single catalog storage."""
        records = await self.fetch_model_records_by_provider(provider)
        if not records:
            raise RuntimeError(f"provider {provider} did not return models")

        for model in records:
            existing = await AIModelRecord.by_provider_and_model_id(model.provider, model.model_id)
            if (
                existing is not None
                and existing.artificial_analysis is not None
                and model.artificial_analysis is None
            ):
                model = model.model_copy(
                    update={"artificial_analysis": existing.artificial_analysis}
                )
            _ = await AIModelRecord.set(model)

        logger.info("ai.event", records_count=len(records), provider=provider)
        return len(records)

    async def sync_models(self) -> int:
        """Sync models from the configured default provider."""
        return await self.sync_models_by_provider(self._settings.llm.provider)

    async def sync_all_providers(self) -> dict[str, int]:
        """Sync models from every configured provider adapter.

        A failing provider is logged and skipped so one dead endpoint cannot
        block the scheduled sync of the remaining providers.
        """
        providers = [
            adapter.provider
            for adapter in self._registry().all()
            if adapter.is_configured()
        ]
        outcomes = await asyncio.gather(
            *(self.sync_models_by_provider(provider) for provider in providers),
            return_exceptions=True,
        )
        results: dict[str, int] = {}
        for provider, outcome in zip(providers, outcomes, strict=True):
            if isinstance(outcome, BaseException):
                logger.warning(
                    "ai.provider_sync_failed", provider=provider, error=str(outcome)
                )
                continue
            results[provider] = outcome

        total = sum(results.values())
        logger.info("ai.event", total=total, results=results)
        return results

    async def get_default_model_ids_by_capability(
        self,
        capability: AICapability,
    ) -> list[str | JsonObject]:
        """Read model ids for the configured default provider and capability."""
        return await self.get_model_ids_by_provider_capability(self._settings.llm.provider, capability)

    async def get_model_ids_by_provider_capability(
        self,
        provider: str,
        capability: AICapability,
    ) -> list[str | JsonObject]:
        """Read model ids for one provider and one AI capability from storage."""
        if provider == LINNEX_LLM_PROVIDER:
            if capability not in {
                AICapability.LLM_CHAT,
                AICapability.LLM_SUMMARIZE,
                AICapability.LLM_FORMAT_MARKDOWN,
                AICapability.LLM_CODEGEN,
                AICapability.LLM_VISION,
            }:
                return []
            options = await self._free_models.read_linnex_llms_model_options()
            linnex_models: list[str | JsonObject] = []
            linnex_models.extend(options)
            return linnex_models
        return (await AIModelRecord.model_ids_by_providers_asc([provider], capability))[provider]

    def get_configured_providers(self) -> list[str]:
        """Configured providers from the canonical adapter registry.

        Linnex LLMs is shown when the free-pool feature is enabled and at
        least one configured free-candidate provider is active.
        """
        settings = self._settings
        registry = self._registry()
        configured_providers = [
            provider
            for provider in OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER
            if registry.has(provider) and registry.get(provider).is_configured()
        ]
        providers: list[str] = []
        if (
            settings.llm.platform_free_pool.enabled
            and any(
                provider in configured_providers
                and provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS
                for provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
            )
        ):
            providers.append(LINNEX_LLM_PROVIDER)
        providers.extend(configured_providers)
        if registry.has(PROVIDER_LITSERVE) and registry.get(PROVIDER_LITSERVE).is_configured():
            providers.append(PROVIDER_LITSERVE)
        return providers

    def get_configured_providers_by_capability(self, capability: AICapability) -> list[str]:
        """Configured providers that support exactly one AI capability."""
        settings = self._settings
        registry = self._registry()
        configured_free_candidates = {
            provider
            for provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER
            if registry.has(provider) and registry.get(provider).is_configured()
        }
        providers: list[str] = []
        for spec in platform_provider_specs_for_capability(capability):
            provider = spec.provider
            if provider == LINNEX_LLM_PROVIDER:
                if (
                    capability in {
                        AICapability.LLM_CHAT,
                        AICapability.LLM_SUMMARIZE,
                        AICapability.LLM_FORMAT_MARKDOWN,
                        AICapability.LLM_CODEGEN,
                        AICapability.LLM_VISION,
                    }
                    and settings.llm.platform_free_pool.enabled
                    and configured_free_candidates
                ):
                    providers.append(provider)
                continue
            if registry.has(provider) and registry.get(provider).is_configured():
                providers.append(provider)
        return providers

    def get_company_custom_providers_by_capability(
        self,
        capability: AICapability,
    ) -> list[CompanyCustomOpenAICompatibleProvider]:
        """Custom-провайдеры активной компании, которые обслуживают capability."""
        company_ai = CompanyAIProviders.from_metadata(require_active_company().metadata)
        return [
            provider
            for provider in company_ai.custom_providers
            if capability.value in provider.capabilities
        ]

    async def get_company_model_ids_by_capability(
        self,
        capability: AICapability,
        provider: str | None,
    ) -> list[str | JsonObject]:
        """Модели каталога активной компании для capability.

        ``custom:<id>`` — модель custom-провайдера компании, другой провайдер — каталог
        платформы, без провайдера — провайдер платформы по умолчанию.
        """
        if not provider:
            return await self.get_default_model_ids_by_capability(capability)
        return (await self.company_model_groups(capability, [provider]))[provider]

    async def company_model_groups(
        self, capability: AICapability, providers: list[str],
    ) -> dict[str, list[str | JsonObject]]:
        platform = [p for p in providers if p != LINNEX_LLM_PROVIDER and not p.startswith(CUSTOM_PROVIDER_REF_PREFIX)]
        groups = await AIModelRecord.model_ids_by_providers_asc(platform, capability)
        if LINNEX_LLM_PROVIDER in providers:
            groups[LINNEX_LLM_PROVIDER] = await self.get_model_ids_by_provider_capability(LINNEX_LLM_PROVIDER, capability)
        custom_refs = [p for p in providers if p.startswith(CUSTOM_PROVIDER_REF_PREFIX)]
        if custom_refs:
            company_ai = CompanyAIProviders.from_metadata(require_active_company().metadata)
            for ref in custom_refs:
                custom_id = ref.removeprefix(CUSTOM_PROVIDER_REF_PREFIX).strip()
                try:
                    custom = company_ai.find_custom(custom_id)
                except KeyError as exc:
                    raise ValueError(f"Unknown custom provider: {custom_id!r}") from exc
                model = custom.model_by_capability.get(capability.value)
                groups[ref] = [model] if model else []
        return groups

    async def require_company_catalog_model(
        self,
        capability: AICapability,
        provider: str,
        model: str,
    ) -> None:
        """Пара provider/model есть в каталоге активной компании для capability, иначе ValueError.

        Каталог — тот же, что видит пользователь: настроенные провайдеры платформы и
        custom-провайдеры компании, модели каждого — ``get_company_model_ids_by_capability``.
        """
        provider_refs = [
            *self.get_configured_providers_by_capability(capability),
            *(
                f"{CUSTOM_PROVIDER_REF_PREFIX}{custom.id}"
                for custom in self.get_company_custom_providers_by_capability(capability)
            ),
        ]
        if provider not in provider_refs:
            raise ValueError(
                f"LLM provider {provider!r} is not in the company catalog "
                + f"for capability {capability.value}"
            )
        model_ids = [
            _catalog_model_value(entry)
            for entry in await self.get_company_model_ids_by_capability(capability, provider)
        ]
        if model not in model_ids:
            raise ValueError(
                f"LLM model {model!r} of provider {provider!r} is not in the company catalog "
                + f"for capability {capability.value}"
            )

    @staticmethod
    def _is_compatible_background_schedule(task: PlatformScheduledTask, interval: int) -> bool:
        if task.target_service != _LLM_SYNC_TARGET_SERVICE:
            return False
        if task.task_name != TASK_SYNC_LLM_MODELS.name:
            return False
        if task.schedule_type != PlatformScheduleType.INTERVAL:
            return False
        if task.interval_seconds != interval:
            return False
        return True

    @staticmethod
    def _is_compatible_platform_free_schedule(task: PlatformScheduledTask, interval: int) -> bool:
        if task.target_service != _LLM_SYNC_TARGET_SERVICE:
            return False
        if task.task_name != TASK_REFRESH_PLATFORM_FREE_MODELS.name:
            return False
        if task.schedule_type != PlatformScheduleType.INTERVAL:
            return False
        if task.interval_seconds != interval:
            return False
        return True

    async def _list_background_schedules(self, interval: int) -> list[PlatformScheduledTask]:
        schedules = await self._scheduler_client.list_schedules(
            PlatformScheduleFilter(
                target_service=_LLM_SYNC_TARGET_SERVICE,
                task_name=TASK_SYNC_LLM_MODELS.name,
                limit=500,
                offset=0,
            )
        )
        schedule_items = list(schedules.items)
        return [task for task in schedule_items if self._is_compatible_background_schedule(task, interval)]

    async def _list_platform_free_schedules(self, interval: int) -> list[PlatformScheduledTask]:
        schedules = await self._scheduler_client.list_schedules(
            PlatformScheduleFilter(
                target_service=_LLM_SYNC_TARGET_SERVICE,
                task_name=TASK_REFRESH_PLATFORM_FREE_MODELS.name,
                limit=500,
                offset=0,
            )
        )
        schedule_items = list(schedules.items)
        return [
            task
            for task in schedule_items
            if self._is_compatible_platform_free_schedule(task, interval)
        ]

    @staticmethod
    def _pick_single_or_raise(tasks: list[PlatformScheduledTask], status: ScheduledTaskStatus) -> PlatformScheduledTask | None:
        matched = [task for task in tasks if task.status == status]
        if not matched:
            return None
        if len(matched) > 1:
            schedule_task_ids = ", ".join(task.schedule_task_id for task in matched)
            raise ValueError(
                f"multiple LLM sync schedules with status={status}: {schedule_task_ids}"
            )
        return matched[0]

    async def start_background_sync(self, interval: int = 60) -> None:
        """Create recurring scheduler task for provider model catalog sync."""
        if interval <= 0:
            raise ValueError("interval must be positive")
        self._sync_interval_seconds = interval
        schedules = await self._list_background_schedules(interval=interval)
        pending = self._pick_single_or_raise(schedules, ScheduledTaskStatus.PENDING)
        if pending is not None:
            self._sync_schedule_task_id = pending.schedule_task_id
            logger.info("ai.schedule_task_id", schedule_task_id=pending.schedule_task_id)
            return
        paused = self._pick_single_or_raise(schedules, ScheduledTaskStatus.PAUSED)
        if paused is not None:
            resumed = await self._scheduler_client.resume_schedule(paused.schedule_task_id)
            self._sync_schedule_task_id = resumed.schedule_task_id
            logger.info("ai.schedule_task_id", schedule_task_id=resumed.schedule_task_id)
            return
        request = PlatformScheduleCreateRequest(
            target_service=_LLM_SYNC_TARGET_SERVICE,
            task_name=TASK_SYNC_LLM_MODELS.name,
            queue_name=_LLM_SYNC_QUEUE_NAME,
            schedule_type=PlatformScheduleType.INTERVAL,
            interval_seconds=interval,
            payload={"system_task": _LLM_SYNC_PAYLOAD_MARKER},
            timezone="UTC",
            run_at=datetime.now(timezone.utc),
        )
        schedule = await self._scheduler_client.create_schedule(request)
        self._sync_schedule_task_id = schedule.schedule_task_id
        logger.info("ai.scheduler.schedule_task_id", schedule_task_id=schedule.schedule_task_id)

    async def start_platform_free_models_sync(self, interval: int) -> None:
        """Create recurring scheduler task for Redis platform free-pool refresh."""
        if interval <= 0:
            raise ValueError("interval must be positive")
        schedules = await self._list_platform_free_schedules(interval=interval)
        pending = self._pick_single_or_raise(schedules, ScheduledTaskStatus.PENDING)
        if pending is not None:
            self._platform_free_schedule_task_id = pending.schedule_task_id
            logger.info("ai.platform.free.pool.sync.schedule_task_id", schedule_task_id=pending.schedule_task_id)
            return
        paused = self._pick_single_or_raise(schedules, ScheduledTaskStatus.PAUSED)
        if paused is not None:
            resumed = await self._scheduler_client.resume_schedule(paused.schedule_task_id)
            self._platform_free_schedule_task_id = resumed.schedule_task_id
            logger.info("ai.platform.free.pool.sync.schedule_task_id", schedule_task_id=resumed.schedule_task_id)
            return
        request = PlatformScheduleCreateRequest(
            target_service=_LLM_SYNC_TARGET_SERVICE,
            task_name=TASK_REFRESH_PLATFORM_FREE_MODELS.name,
            queue_name=_LLM_SYNC_QUEUE_NAME,
            schedule_type=PlatformScheduleType.INTERVAL,
            interval_seconds=interval,
            payload={"system_task": _PLATFORM_FREE_MODELS_PAYLOAD_MARKER},
            timezone="UTC",
            run_at=datetime.now(timezone.utc),
        )
        schedule = await self._scheduler_client.create_schedule(request)
        self._platform_free_schedule_task_id = schedule.schedule_task_id
        logger.info("ai.platform.free.pool.sync.schedule_task_id", schedule_task_id=schedule.schedule_task_id)

    async def stop_background_sync(self) -> None:
        """Cancel recurring provider model catalog sync."""
        if not self._sync_schedule_task_id:
            return
        _ = await self._scheduler_client.cancel_schedule(self._sync_schedule_task_id)
        logger.info("ai.schedule_task_id", schedule_task_id=self._sync_schedule_task_id)
        self._sync_schedule_task_id = None

    async def stop_platform_free_models_sync(self) -> None:
        """Cancel recurring Redis platform free-pool refresh."""
        if not self._platform_free_schedule_task_id:
            return
        _ = await self._scheduler_client.cancel_schedule(self._platform_free_schedule_task_id)
        logger.info("ai.platform.free.pool.sync.schedule_task_id", schedule_task_id=self._platform_free_schedule_task_id)
        self._platform_free_schedule_task_id = None
