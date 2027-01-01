"""Persistence and scheduling service for the canonical AI model catalog."""

import asyncio
from collections.abc import Sequence
from datetime import timedelta

from core.ai.adapters import AIProviderAdapter, create_model_catalog_adapter_registry
from core.ai.adapters.catalog_base import catalog_error_fields
from core.ai.company_settings import (
    CUSTOM_PROVIDER_REF_PREFIX,
    CompanyAIProviders,
    CompanyCustomOpenAICompatibleProvider,
)
from core.ai.free_pool import PlatformFreeModelsCache, free_options_for_capability
from core.ai.model_limits import custom_model_eligible
from core.ai.models import AIModelRecord
from core.ai.providers import (
    LINNEX_LLM_PROVIDER,
    OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS,
    PROVIDER_INFERENCE,
    ZERO_PRICE_LLM_PROVIDER_SLUGS,
    AICapability,
    platform_provider_specs_for_capability,
)
from core.ai.router_network import available_route, scoped_proxy
from core.ai.task_names import TASK_REFRESH_PLATFORM_FREE_MODELS, TASK_SYNC_LLM_MODELS
from core.clients.scheduler_client import SchedulerClient
from core.config.base import BaseSettings
from core.config.llm_openai_compat import (
    embedding_probe_base_url,
    llm_provider_block,
    provider_catalog_urls,
)
from core.config.models import LLMConfig, ProxyConfig
from core.context import require_active_company
from core.db.advisory_lock import try_session_advisory_lock
from core.logging import get_logger
from core.scheduler.models import (
    PlatformScheduleCreateRequest,
    PlatformScheduledTask,
    PlatformScheduleFilter,
    PlatformScheduleType,
    ScheduledTaskStatus,
)
from core.types import JsonObject
from core.utils.time import utcnow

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


def selectable_model_ids(entries: Sequence[str | JsonObject]) -> list[str]:
    return [_catalog_model_value(entry) for entry in entries if isinstance(entry, str) or not entry.get("unavailable_reason")]


def can_probe_on_sync(adapter: AIProviderAdapter, llm: LLMConfig, proxy: ProxyConfig) -> bool:
    """A catalog read grant never authorizes an embedding request."""
    if not adapter.probe_embeddings_on_sync():
        return False
    if adapter.provider == PROVIDER_INFERENCE:
        return True
    try:
        base = embedding_probe_base_url(llm, adapter.provider)
        route = available_route(proxy, adapter.provider, base)
    except ValueError:
        logger.warning("ai.catalog.invalid_probe_endpoint", provider=adapter.provider)
        return False
    return route not in ("blocked", "no_proxy")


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

    def _adapter(self, provider: str) -> AIProviderAdapter:
        normalized_provider = provider.strip()
        registry = self._registry()
        if not registry.has(normalized_provider):
            raise ValueError(f"Unknown provider: {provider}")
        return registry.get(normalized_provider)

    async def fetch_model_records_by_provider(self, provider: str) -> list[AIModelRecord]:
        """Fetch full provider model records from dynamic discovery and probes."""
        return await self._adapter(provider).list_models(probe_embeddings=True)

    async def discover_model_records_by_provider(self, provider: str) -> list[AIModelRecord]:
        """Discover models with at least one operation the platform can invoke."""
        records = await self._adapter(provider).list_models(probe_embeddings=False)
        # Batch-only and unsupported entries must still reach sync_catalog so
        # previously advertised capabilities can be cleared from storage.
        return [record for record in records if record.capabilities]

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

    async def sync_models_by_provider(self, provider: str) -> int:
        """Sync model records from one provider into the single catalog storage."""
        return await self._sync_provider(self._adapter(provider), await scoped_proxy(self._settings.proxy))

    async def _sync_provider(
        self, adapter: AIProviderAdapter, proxy: ProxyConfig, *, catalog_only: bool = False,
    ) -> int:
        provider = adapter.provider
        # Coalesce competing schedulers before discovery. Never let a slow old result
        # resurrect a model removed by a newer (possibly empty) catalog.
        async with try_session_advisory_lock(self._settings.database.shared_url, "ai_models", provider) as acquired:
            if not acquired:
                raise RuntimeError(f"catalog sync already running for {provider}")
            probes = not catalog_only and can_probe_on_sync(adapter, self._settings.llm, proxy)
            records = await adapter.list_models(probe_embeddings=probes)
            count = await AIModelRecord.publish_catalog(
                provider, records, authoritative=adapter.authoritative_catalog, chat_only=catalog_only,
            )
        logger.info("ai.event", records_count=count, provider=provider)
        return count

    async def sync_models(self) -> int:
        """Sync models from the configured default provider."""
        return await self.sync_models_by_provider(self._settings.llm.provider)

    async def refresh_free_pool(self, *, scheduled: bool = False) -> JsonObject:
        """Observe current tariffs before publication, without making inference requests."""
        providers = PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS
        if scheduled:
            # Regular discovery also refreshes prices. Reuse its work if it will
            # remain valid until the next publication. Account quotas have no price TTL.
            pool = self._settings.llm.platform_free_pool
            providers = ZERO_PRICE_LLM_PROVIDER_SLUGS
            cutoff = utcnow() - timedelta(seconds=pool.cache_ttl_seconds - pool.refresh_interval_seconds)
            fresh = await AIModelRecord.objects.filter(
                provider__in=list(providers), is_free=True, last_seen_at__gt=cutoff,
            ).values("provider").all()
            providers = providers.difference(row["provider"] for row in fresh)
        _, failures = await self._sync_providers(chat_providers=providers)
        result = await self._free_models.refresh()
        result["catalog_failures"] = failures
        return result

    async def sync_all_providers(self) -> dict[str, int]:
        """Sync models from every configured provider adapter."""
        counts, _ = await self._sync_providers(chat_providers=None)
        return counts

    async def _sync_providers(
        self, *, chat_providers: frozenset[str] | None,
    ) -> tuple[dict[str, int], list[str]]:
        """Isolate failures by provider and only expose provider names to operators."""
        if chat_providers == frozenset():
            return {}, []
        proxy = await scoped_proxy(self._settings.proxy)
        providers: dict[str, AIProviderAdapter] = {}
        failures: list[str] = []
        for adapter in self._registry().all():
            if chat_providers is not None and adapter.provider not in chat_providers:
                continue
            if not adapter.can_discover():
                continue
            provider = adapter.provider
            if provider != PROVIDER_INFERENCE:
                cfg = llm_provider_block(self._settings.llm, provider)
                if cfg is None:
                    continue
                try:
                    _, endpoint = provider_catalog_urls(provider, cfg)
                    route = available_route(proxy, provider, endpoint, catalog=True)
                except ValueError:
                    failures.append(provider)
                    logger.warning("ai.catalog.invalid_endpoint", provider=provider)
                    continue
                if route == "blocked":
                    continue
                if route == "no_proxy":
                    failures.append(provider)
                    logger.warning("ai.catalog.no_permitted_proxy", provider=provider)
                    continue
            providers[provider] = adapter
        outcomes = await asyncio.gather(
            *(self._sync_provider(adapter, proxy, catalog_only=chat_providers is not None) for adapter in providers.values()),
            return_exceptions=True,
        )
        results: dict[str, int] = {}
        for provider, outcome in zip(providers, outcomes, strict=True):
            if isinstance(outcome, asyncio.CancelledError):
                raise outcome
            if isinstance(outcome, BaseException):
                failures.append(provider)
                logger.warning(
                    "ai.provider_sync_failed", provider=provider, **catalog_error_fields(outcome)
                )
                continue
            results[provider] = outcome

        total = sum(results.values())
        logger.info("ai.event", total=total, results=results)
        return results, sorted(failures)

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
        pool = settings.llm.platform_free_pool
        if pool.enabled and (pool.local_fallback or set(configured_providers).intersection(PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER)):
            providers.append(LINNEX_LLM_PROVIDER)
        providers.extend(configured_providers)
        if registry.has(PROVIDER_INFERENCE) and registry.get(PROVIDER_INFERENCE).is_configured():
            providers.append(PROVIDER_INFERENCE)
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
                pool = settings.llm.platform_free_pool
                if pool.enabled and (configured_free_candidates or pool.local_fallback and capability != AICapability.LLM_VISION):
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
            if capability.value in provider.capabilities and custom_model_eligible(
                self._settings.llm, capability, provider.base_url, provider.model_by_capability.get(capability.value),
            )
        ]

    async def get_company_model_ids_by_capability(
        self,
        capability: AICapability,
        provider: str,
    ) -> list[str | JsonObject]:
        """Модели указанного провайдера, доступные для задачи активной компании."""
        if not provider.startswith(CUSTOM_PROVIDER_REF_PREFIX) and provider not in self.get_configured_providers_by_capability(capability):
            return []
        return (await self.company_model_groups(capability, [provider]))[provider]

    async def company_model_groups(
        self, capability: AICapability, providers: list[str],
    ) -> dict[str, list[str | JsonObject]]:
        platform = [p for p in providers if p != LINNEX_LLM_PROVIDER and not p.startswith(CUSTOM_PROVIDER_REF_PREFIX)]
        groups = await AIModelRecord.model_ids_by_providers_asc(platform, capability)
        if LINNEX_LLM_PROVIDER in providers:
            pins = await self._free_models.read_linnex_llms_model_options()
            groups[LINNEX_LLM_PROVIDER] = list(free_options_for_capability(pins, capability, surface="node"))
        custom_refs = [p for p in providers if p.startswith(CUSTOM_PROVIDER_REF_PREFIX)]
        if custom_refs:
            company_ai = CompanyAIProviders.from_metadata(require_active_company().metadata)
            for ref in custom_refs:
                custom_id = ref.removeprefix(CUSTOM_PROVIDER_REF_PREFIX)
                try:
                    custom = company_ai.find_custom(custom_id)
                except KeyError as exc:
                    raise ValueError(f"Unknown custom provider: {custom_id!r}") from exc
                model = custom.model_by_capability.get(capability.value)
                eligible = custom_model_eligible(self._settings.llm, capability, custom.base_url, model)
                groups[ref] = [model] if model and eligible else []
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
        model_ids = selectable_model_ids((await self.company_model_groups(capability, [provider]))[provider])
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
            run_at=utcnow(),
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
            run_at=utcnow(),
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
