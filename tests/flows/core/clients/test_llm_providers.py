"""
Тесты LLM провайдеров и конфигурации нод.

Проверяем:
- Привязка разрешённого подключения и адреса в рантайме
- Явный выбор провайдера независимо от base_url
- Передача параметров из конфига ноды в LLMClient
- Синхронизация моделей от провайдеров
"""

import os
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timezone

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.effective_llm_config import resolve_effective_llm_config_for_node
from core.ai.adapters.catalog_base import AIProviderAdapterError
from core.ai.free_pool import PlatformFreeModelsCache
from core.ai.llm_config import router_connection_id
from core.ai.llm_models_service import LLMModelsService
from core.ai.task_names import TASK_SYNC_LLM_MODELS
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.client import LLMClient
from core.clients.llm.provider_resolution import (
    _get_default_base_url,
)
from core.clients.llm.runtime import LLMClientFactory
from core.clients.redis_client import RedisClient
from core.clients.scheduler_client import SchedulerClient
from core.clients.service_client import ServiceClient
from core.config import get_settings
from core.config.models import LLMConfig, OpenRouterProviderConfig, YandexLLMProviderConfig
from core.context import clear_context
from core.scheduler.models import (
    PlatformScheduleCreateRequest,
    PlatformScheduledTask,
    PlatformScheduleFilter,
    PlatformScheduleType,
    ScheduledTaskStatus,
)
from tests.fixtures.live_catalog import CatalogReader, SyncCatalog, catalog_provider
from tests.fixtures.llm_runtime import LiveCatalog
from tests.flows.fixtures.llm_runner import make_llm_runner


def _factory(llm: LLMConfig) -> LLMClientFactory:
    settings = get_settings()
    redis_client = RedisClient(settings.database.redis_url)
    return LLMClientFactory(
        CandidateCooldownStore(redis_client),
        PlatformFreeModelsCache(redis_client, settings),
        llm,
        settings.server,
    )


@contextmanager
def transport_mode() -> Generator[None]:
    """Конструируем LLMClient без запроса к провайдеру. Внутри блока нет await."""
    saved = {key: os.environ.pop(key, None) for key in ("TESTING", "PYTEST_CURRENT_TEST")}
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is not None:
                os.environ[key] = value


class TestLLMTransportWithCustomCredentials:
    @pytest.mark.parametrize("url", [
        "https://api.openai.com/v1", "https://openrouter.ai/api/v1", "https://bothub.chat/api/v2/openai/v1",
        "https://llm.api.cloud.yandex.net/v1", "https://api.groq.com/openai/v1", "https://api.cerebras.ai/v1",
        "https://generativelanguage.googleapis.com/v1beta/openai", "https://router.huggingface.co/v1",
        "https://integrate.api.nvidia.com/v1", "https://api.mistral.ai/v1", "https://api.z.ai/api/paas/v4",
        "https://api.sambanova.ai/v1", "https://api.deepinfra.com/v1/openai", "https://example.test/v1",
        "https://example.test/api.openai.com/v1", "@var:endpoint",
    ])
    def test_url_cannot_choose_provider(self, url: str) -> None:
        with transport_mode(), pytest.raises(ValueError, match="provider and model"):
            _ = _factory(LLMConfig()).create(model_name="gpt-4", connection_id="a" * 64, base_url=url)

    @pytest.mark.parametrize(("provider", "model"), [
        (None, "openai:gpt-4"), ("openai", None), (None, "gpt-4"), (None, None),
    ])
    def test_incomplete_choice_does_not_inherit_transport(self, provider: str | None, model: str | None) -> None:
        with transport_mode(), pytest.raises(ValueError, match="provider and model"):
            _ = _factory(LLMConfig()).create(provider=provider, model_name=model, connection_id="a" * 64)

    def test_model_id_is_opaque_and_cannot_redirect_a_candidate(self) -> None:
        with transport_mode():
            client = _factory(LLMConfig()).create(
                provider="openai", model_name="openrouter:gpt-4", connection_id="b" * 64,
                base_url="https://example.test/v1",
            )
        assert isinstance(client, LLMClient)
        assert (client.llm_provider, client.model) == ("openai", "openrouter:gpt-4")

    @pytest.mark.parametrize("primary", ["openai", "linnex_llm"])
    def test_fallback_requires_its_own_provider(self, primary: str) -> None:
        with transport_mode(), pytest.raises(ValueError, match=r"fallback_models\[0\].provider"):
            _ = _factory(LLMConfig()).create(
                provider=primary, model_name="free" if primary == "linnex_llm" else "gpt-4",
                fallback_models=[{"model": "backup"}],
            )

    @pytest.mark.parametrize("provider", ["openai", "bothub", "openrouter", "custom_openai_compatible"])
    def test_explicit_provider(self, provider: str) -> None:
        url = "https://proxy.example/v1"
        reference = router_connection_id("custom:team", "ciphertext")
        with transport_mode():
            client = _factory(LLMConfig()).create(
                model_name="gpt-4", connection_id=reference, base_url=url, provider=provider,
            )
        assert isinstance(client, LLMClient)
        assert client.connection_id == reference and client.base_url == url
        assert client.model == "gpt-4" and client.llm_provider == provider
        assert all("api_key" not in candidate.model_dump() for candidate in client.static_candidates)


class TestLlmNodeLLMConfig:
    @pytest.mark.parametrize("as_dict", [False, True], ids=["typed", "dict"])
    async def test_runner_creates_configured_client(self, di: FlowsDi, as_dict: bool) -> None:
        supplied = NodeLLMConfig(model="chat", temperature=0.5, provider="openrouter", max_tokens=777)
        node = NodeConfig(node_id="test_node", node_type=NodeType.LLM_NODE, name="Test", prompt="Test", llm=supplied)
        if as_dict:
            node = NodeConfig.model_validate(node.model_dump(mode="json"))
        runner = make_llm_runner(di=di, node_config=node, prompt="Test")
        clear_context()
        effective = await resolve_effective_llm_config_for_node(node, None, llm_models_service=di.llm_models_service)
        with transport_mode():
            client, limit = runner._resolve_llm_client(effective_llm=effective)
        assert isinstance(client, LLMClient)
        assert client.model == "chat" and client.temperature == 0.5
        assert client.llm_provider == "openrouter" and client.connection_id
        assert client.max_tokens == limit == 777
        assert client.billing.cost_origin == effective.cost_origin == "platform"


def _llm_sync_interval(unique_id: str) -> int:
    return 10_000 + int(unique_id[:4], 16)


def _llm_sync_service(di: FlowsDi) -> LLMModelsService:
    from core.config import get_settings

    settings = get_settings()
    return LLMModelsService(
        SchedulerClient(ServiceClient()),
        PlatformFreeModelsCache(di.redis_client, settings),
        settings,
    )


async def _create_llm_sync_schedule(
    client: SchedulerClient,
    interval_seconds: int,
) -> PlatformScheduledTask:
    return await client.create_schedule(
        PlatformScheduleCreateRequest(
            target_service="flows",
            task_name=TASK_SYNC_LLM_MODELS.name,
            queue_name=TASK_SYNC_LLM_MODELS.queue,
            schedule_type=PlatformScheduleType.INTERVAL,
            interval_seconds=interval_seconds,
            payload={"system_task": "llm_models_background_sync"},
            timezone="UTC",
            run_at=datetime.now(timezone.utc),
        )
    )


async def _open_llm_sync_schedules(
    client: SchedulerClient,
    interval_seconds: int,
) -> list[PlatformScheduledTask]:
    page = await client.list_schedules(
        PlatformScheduleFilter(
            target_service="flows",
            task_name=TASK_SYNC_LLM_MODELS.name,
            limit=500,
            offset=0,
        )
    )
    return [
        task
        for task in page.items
        if task.interval_seconds == interval_seconds
        and task.schedule_type == PlatformScheduleType.INTERVAL
        and task.status in {ScheduledTaskStatus.PENDING, ScheduledTaskStatus.PAUSED}
    ]


async def _cancel_llm_sync_schedule(client: SchedulerClient, schedule_task_id: str) -> None:
    current = await client.get_schedule(schedule_task_id)
    if current.status == ScheduledTaskStatus.CANCELLED:
        return
    _ = await client.cancel_schedule(schedule_task_id)


class TestLLMModelsServiceSchedulerIdempotency:
    @pytest.mark.asyncio
    async def test_start_background_sync_reuses_existing_pending_schedule(
        self,
        di: FlowsDi,
        unique_id: str,
    ) -> None:
        client = SchedulerClient(ServiceClient())
        interval_seconds = _llm_sync_interval(unique_id)
        created = await _create_llm_sync_schedule(client, interval_seconds)
        service = _llm_sync_service(di)
        try:
            before = [
                task.schedule_task_id
                for task in await _open_llm_sync_schedules(client, interval_seconds)
            ]
            await service.start_background_sync(interval=interval_seconds)
            after = [
                task.schedule_task_id
                for task in await _open_llm_sync_schedules(client, interval_seconds)
            ]
            current = await client.get_schedule(created.schedule_task_id)
        finally:
            await _cancel_llm_sync_schedule(client, created.schedule_task_id)

        assert before == [created.schedule_task_id]
        assert after == before
        assert service._sync_schedule_task_id == created.schedule_task_id
        assert current.status == ScheduledTaskStatus.PENDING

    @pytest.mark.asyncio
    async def test_start_background_sync_resumes_paused_schedule(
        self,
        di: FlowsDi,
        unique_id: str,
    ) -> None:
        client = SchedulerClient(ServiceClient())
        interval_seconds = _llm_sync_interval(unique_id)
        created = await _create_llm_sync_schedule(client, interval_seconds)
        service = _llm_sync_service(di)
        try:
            paused = await client.pause_schedule(created.schedule_task_id)
            assert paused.status == ScheduledTaskStatus.PAUSED
            await service.start_background_sync(interval=interval_seconds)
            current = await client.get_schedule(created.schedule_task_id)
            open_ids = [
                task.schedule_task_id
                for task in await _open_llm_sync_schedules(client, interval_seconds)
            ]
        finally:
            await _cancel_llm_sync_schedule(client, created.schedule_task_id)

        assert current.status == ScheduledTaskStatus.PENDING
        assert current.schedule_task_id == created.schedule_task_id
        assert service._sync_schedule_task_id == created.schedule_task_id
        assert open_ids == [created.schedule_task_id]

    @pytest.mark.asyncio
    async def test_start_background_sync_raises_on_duplicates(
        self,
        di: FlowsDi,
        unique_id: str,
    ) -> None:
        client = SchedulerClient(ServiceClient())
        interval_seconds = _llm_sync_interval(unique_id)
        first = await _create_llm_sync_schedule(client, interval_seconds)
        second = await _create_llm_sync_schedule(client, interval_seconds)
        service = _llm_sync_service(di)
        try:
            with pytest.raises(ValueError, match="multiple LLM sync schedules"):
                await service.start_background_sync(interval=interval_seconds)
        finally:
            await _cancel_llm_sync_schedule(client, first.schedule_task_id)
            await _cancel_llm_sync_schedule(client, second.schedule_task_id)

    @pytest.mark.asyncio
    async def test_stop_background_sync_cancels_cached_schedule_id(
        self,
        di: FlowsDi,
        unique_id: str,
    ) -> None:
        client = SchedulerClient(ServiceClient())
        interval_seconds = _llm_sync_interval(unique_id)
        created = await _create_llm_sync_schedule(client, interval_seconds)
        service = _llm_sync_service(di)
        service._sync_schedule_task_id = created.schedule_task_id
        await service.stop_background_sync()
        current = await client.get_schedule(created.schedule_task_id)

        assert current.status == ScheduledTaskStatus.CANCELLED
        assert service._sync_schedule_task_id is None


@pytest.fixture
def flow_provider_catalog(di: FlowsDi, discover_live_catalog: CatalogReader) -> LiveCatalog:
    from apps.flows.config import get_settings as flow_settings
    from core.config.llm_openai_compat import provider_is_configured_for_free_pool

    async def read(provider: str):
        llm = flow_settings().llm
        if provider == "bothub":
            assert llm.bothub and llm.bothub.api_key, "BotHub API key не настроен в конфиге"
        if provider == "openrouter" and not provider_is_configured_for_free_pool(llm, provider):
            pytest.skip("OpenRouter API key не настроен в конфиге")
        if provider == "openai" and not (llm.openai and llm.openai.api_key):
            pytest.skip("OpenAI не настроен: в LLMConfig нет openai или api_key")
        try:
            return await discover_live_catalog(
                provider, load=di.llm_models_service.discover_model_records_by_provider, required=True,
            )
        except AIProviderAdapterError as exc:
            if exc.status_code in (401, 403):
                if provider == "openrouter":
                    pytest.skip("OpenRouter API отклонил запрос (неверный или отозванный ключ, ограничение доступа)")
                if provider == "bothub":
                    raise AssertionError("BotHub API отклонил запрос (неверный или отозванный ключ, ограничение доступа)") from exc
            raise

    return read


async def _catalog_ids(catalog: LiveCatalog, provider: str) -> list[str]:
    records = await catalog(provider)
    assert isinstance(records, list) and records, f"{provider}: каталог моделей пуст"
    ids = [row.model_id for row in records]
    assert all(isinstance(model_id, str) and model_id.strip() for model_id in ids)
    return ids


@pytest.mark.network
@pytest.mark.timeout(120)
class TestLLMModelsServiceRealAPI:
    """Реальные каталоги поставщиков через Router."""

    @pytest.mark.asyncio
    @catalog_provider("bothub")
    async def test_fetch_bothub_models_real_api(self, flow_provider_catalog: LiveCatalog, provider: str) -> None:
        _ = await _catalog_ids(flow_provider_catalog, provider)

    @pytest.mark.asyncio
    @catalog_provider("openrouter")
    async def test_fetch_openrouter_models_real_api(self, flow_provider_catalog: LiveCatalog, provider: str) -> None:
        models = await _catalog_ids(flow_provider_catalog, provider)
        assert any("gpt" in m.lower() or "claude" in m.lower() for m in models), "OpenRouter должен содержать GPT или Claude модели"

    @pytest.mark.asyncio
    @catalog_provider("openai")
    async def test_fetch_openai_models_real_api(self, flow_provider_catalog: LiveCatalog, provider: str) -> None:
        models = await _catalog_ids(flow_provider_catalog, provider)
        assert any(
            family in m.lower() for m in models for family in ("gpt", "davinci", "whisper", "embedding")
        ), "OpenAI должен содержать GPT, Davinci, Whisper или Embedding модели"

    @pytest.mark.asyncio
    @pytest.mark.catalog_writer
    async def test_sync_models_saves_correct_provider(
        self, di: FlowsDi, flow_provider_catalog: LiveCatalog,
    ) -> None:
        """
        Полный цикл синхронизации: fetch от реального API и сохранение в БД.
        """
        from apps.flows.config import get_settings
        from core.ai.models import AIModelRecord

        settings = get_settings()
        provider = settings.llm.provider

        # Проверяем что провайдер настроен
        if provider == "bothub":
            assert settings.llm.bothub and settings.llm.bothub.api_key, "BotHub API key не настроен"
        if provider == "openrouter":
            if not (settings.llm.openrouter and settings.llm.openrouter.api_key):
                pytest.skip("OpenRouter API key не настроен")
            _ = await flow_provider_catalog(provider)

        service = di.llm_models_service

        # Синхронизируем
        count = await service.sync_models()

        assert count > 0, f"Должны синхронизироваться модели от {provider}"

        # Проверяем что модели сохранились в БД
        saved_models = await AIModelRecord.list_unordered_by_provider(provider)

        assert len(saved_models) > 0
        for model in saved_models:
            assert model.provider == provider
            assert isinstance(model.model_id, str)
            assert len(model.model_id) > 0

        print(f"Синхронизировано {count} моделей от {provider}")
        print(f"В БД сохранено {len(saved_models)} моделей")

    @pytest.mark.asyncio
    async def test_sync_all_providers_real_api(self, synced_live_catalog: SyncCatalog) -> None:
        """
        Синхронизация моделей от ВСЕХ настроенных провайдеров.
        """
        from apps.flows.config import get_settings
        from core.ai.models import AIModelRecord

        settings = get_settings()

        # Проверяем что хотя бы один провайдер настроен
        has_bothub = settings.llm.bothub and settings.llm.bothub.api_key
        has_openrouter = settings.llm.openrouter and settings.llm.openrouter.api_key
        has_openai = settings.llm.openai and settings.llm.openai.api_key

        assert has_bothub or has_openrouter or has_openai, (
            "Нет настроенных провайдеров (bothub/openrouter/openai)"
        )

        results = await synced_live_catalog()

        # Репозиторий только upsert; записи снятые с API не удаляются — в БД может быть больше строк.
        for provider, count in results.items():
            if count > 0:
                models = await AIModelRecord.list_unordered_by_provider(provider)
                assert len(models) >= count, (
                    f"В БД должно быть не меньше моделей {provider}, чем синхронизировано"
                )

    @pytest.mark.asyncio
    @catalog_provider("bothub")
    async def test_bothub_models_response_structure(self, flow_provider_catalog: LiveCatalog, provider: str) -> None:
        records = await flow_provider_catalog(provider)
        assert records, "Должны извлечь хотя бы одну модель"
        assert all(record.provider == provider and record.model_id.strip() for record in records)


class TestLLMTransportYandex:
    @pytest.mark.parametrize(
        ("custom", "platform_folder", "selected_folder", "expected"),
        [
            (False, "platform-folder", None, "platform-folder"),
            (False, "", None, None),
            (True, "platform-folder", "user-folder", "user-folder"),
            (True, "platform-folder", None, None),
            (True, None, None, None),
        ],
    )
    def test_folder_and_model_uri(
        self, custom: bool, platform_folder: str | None, selected_folder: str | None, expected: str | None,
    ) -> None:
        config = LLMConfig(
            provider="openai" if custom else "yandex",
            default_model="yandexgpt",
            default_strategy="configured",
            yandex=YandexLLMProviderConfig(api_key="platform-key", folder_id=platform_folder)
            if platform_folder is not None else None,
        )
        url = "https://llm.api.cloud.yandex.net/v1"

        def create() -> LLMClient:
            with transport_mode():
                client = _factory(config).create(
                    model_name="gpt://other/yandexgpt-5.1/latest" if custom else "yandexgpt",
                    provider="yandex", base_url=url if custom else None,
                    connection_id=router_connection_id("yandex", "user-key") if custom else None, folder_id=selected_folder,
                )
            assert isinstance(client, LLMClient)
            return client

        if expected is None:
            with pytest.raises(ValueError, match="folder_id"):
                _ = create()
            return
        client = create()
        assert client.base_url == url
        assert client.static_candidates[0].folder_id == expected
        assert client.connection_id == router_connection_id("yandex", "user-key" if custom else "platform-key")
        if custom:
            assert client.model == f"gpt://{expected}/yandexgpt-5.1/latest"


class TestGetDefaultBaseUrl:
    @pytest.mark.parametrize(
        ("provider", "url"),
        [
            ("openrouter", "https://openrouter.ai/api/v1"),
            ("bothub", "https://openai.bothub.chat/v1"),
            ("openai", "https://api.openai.com/v1"),
            ("yandex", "https://llm.api.cloud.yandex.net/v1"),
            ("groq", "https://api.groq.com/openai/v1"),
            ("cerebras", "https://api.cerebras.ai/v1"),
            ("google", "https://generativelanguage.googleapis.com/v1beta/openai"),
            ("huggingface", "https://router.huggingface.co/v1"),
            ("nvidia", "https://integrate.api.nvidia.com/v1"),
            ("mistral", "https://api.mistral.ai/v1"),
            ("zai", "https://api.z.ai/api/paas/v4"),
            ("sambanova", "https://api.sambanova.ai/v1"),
            ("deepinfra", "https://api.deepinfra.com/v1/openai"),
        ],
    )
    def test_get_default_base_url_external_provider(self, provider: str, url: str) -> None:
        assert _get_default_base_url(provider, _factory(LLMConfig())) == url

    def test_get_default_base_url_unknown_provider_raises(self) -> None:
        with pytest.raises(ValueError, match="Unknown LLM provider"):
            _ = _get_default_base_url("unknown", _factory(LLMConfig()))

    def test_configured_url_is_normalized(self) -> None:
        config = LLMConfig(openrouter=OpenRouterProviderConfig(base_url="https://proxy.example/v1/"))
        assert _get_default_base_url("openrouter", _factory(config)) == "https://proxy.example/v1"
