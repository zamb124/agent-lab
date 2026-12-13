"""
Тесты LLM провайдеров и конфигурации нод.

Проверяем:
- Резолюция api_key и base_url (прямая и через @var:)
- Определение провайдера по base_url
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
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.state import ExecutionState
from core.ai.adapters.catalog_base import AIProviderAdapterError
from core.ai.free_pool import PlatformFreeModelsCache
from core.ai.llm_models_service import LLMModelsService
from core.ai.task_names import TASK_SYNC_LLM_MODELS
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.client import LLMClient
from core.clients.llm.provider_resolution import (
    _detect_provider,
    _get_default_base_url,
    _resolve_var,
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
from core.types import JsonObject
from core.variables import VariableResolutionError
from tests.fixtures.billing import make_test_billing_service


def _factory(llm: LLMConfig) -> LLMClientFactory:
    settings = get_settings()
    redis_client = RedisClient(settings.database.redis_url)
    return LLMClientFactory(
        make_test_billing_service(),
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


class TestResolveVar:
    """Тесты резолюции @var: переменных."""

    def test_resolve_var_none_returns_none(self):
        """None value возвращает None."""
        result = _resolve_var(None, None)
        assert result is None

    def test_resolve_var_empty_returns_none(self):
        """Пустая строка возвращает None."""
        result = _resolve_var("", None)
        assert result is None

    def test_resolve_var_direct_value_returned_as_is(self):
        """Прямое значение (без @var:) возвращается без изменений."""
        result = _resolve_var("sk-test-key-123", None)
        assert result == "sk-test-key-123"

    def test_resolve_var_from_state_variables(self, unique_id: str) -> None:
        """@var:key резолвится из state.variables."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id="test:session",
            variables={"my_api_key": "sk-resolved-key"},
        )
        result = _resolve_var("@var:my_api_key", state.variables)
        assert result == "sk-resolved-key"

    def test_resolve_var_missing_key_raises_error(self, unique_id: str) -> None:
        """Отсутствующий ключ вызывает VariableResolutionError."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id="test:session",
            variables={"other_key": "value"},
        )
        with pytest.raises(VariableResolutionError):
            _ = _resolve_var("@var:missing_key", state.variables)

    def test_resolve_var_no_state_raises_error(self):
        """@var: без state вызывает VariableResolutionError."""
        with pytest.raises(VariableResolutionError):
            _ = _resolve_var("@var:my_key", None)

    def test_resolve_var_empty_variables_raises_error(self, unique_id: str) -> None:
        """@var: с пустыми variables вызывает VariableResolutionError."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id="test:session",
            variables={},
        )
        with pytest.raises(VariableResolutionError):
            _ = _resolve_var("@var:my_key", state.variables)


class TestDetectProvider:
    """Тесты определения провайдера по base_url."""

    def test_detect_provider_openrouter(self):
        """Определяет openrouter по base_url."""
        result = _detect_provider("https://openrouter.ai/api/v1")
        assert result == "openrouter"

    def test_detect_provider_bothub(self):
        """Определяет bothub по base_url."""
        result = _detect_provider("https://bothub.chat/api/v2/openai/v1")
        assert result == "bothub"

    def test_detect_provider_openai(self):
        """Определяет openai по base_url."""
        result = _detect_provider("https://api.openai.com/v1")
        assert result == "openai"

    def test_detect_provider_none_for_litserve_rag_url(self):
        """LitServe больше не является LLM provider."""
        result = _detect_provider("http://127.0.0.1:8014/v1")
        assert result is None

    def test_detect_provider_yandex(self):
        result = _detect_provider("https://llm.api.cloud.yandex.net/v1")
        assert result == "yandex"

    @pytest.mark.parametrize(
        ("url", "provider"),
        [
            ("https://api.groq.com/openai/v1", "groq"),
            ("https://api.cerebras.ai/v1", "cerebras"),
            ("https://generativelanguage.googleapis.com/v1beta/openai", "google"),
            ("https://models.github.ai/inference", "github"),
            ("https://router.huggingface.co/v1", "huggingface"),
            ("https://integrate.api.nvidia.com/v1", "nvidia"),
            ("https://api.mistral.ai/v1", "mistral"),
            ("https://api.z.ai/api/paas/v4", "zai"),
            ("https://api.sambanova.ai/v1", "sambanova"),
            ("https://api.deepinfra.com/v1/openai", "deepinfra"),
        ],
    )
    def test_detect_provider_external_openai_compatible(self, url: str, provider: str):
        result = _detect_provider(url)
        assert result == provider

    def test_detect_provider_none_for_unknown(self):
        """None для неизвестного URL."""
        result = _detect_provider("https://custom.llm.provider/v1")
        assert result is None

    def test_detect_provider_none_for_empty(self):
        """None для пустого URL."""
        result = _detect_provider(None)
        assert result is None
        result = _detect_provider("")
        assert result is None


class TestLLMTransportWithCustomCredentials:
    @pytest.mark.parametrize(
        ("provider", "url", "key", "variables", "expected_provider"),
        [
            (None, "https://api.openai.com/v1", "custom-key", {}, "openai"),
            (None, "@var:endpoint", "@var:token", {"token": "custom-key", "endpoint": "https://bothub.chat/api/v2/openai/v1"}, "bothub"),
            (None, "https://openrouter.ai/api/v1", "custom-key", {}, "openrouter"),
            ("bothub", "https://proxy.example/v1", "custom-key", {}, "bothub"),
        ],
    )
    def test_explicit_or_detected_provider(
        self, provider: str | None, url: str, key: str, variables: JsonObject, expected_provider: str,
    ) -> None:
        config = LLMConfig(
            provider="openai", default_model="gpt-4", default_strategy="configured",
            openrouter=OpenRouterProviderConfig(site_url="https://example.com", site_name="Test"),
        )
        with transport_mode():
            client = _factory(config).create(
                model_name="gpt-4", api_key=key, base_url=url, provider=provider, variables=variables,
            )
        assert isinstance(client, LLMClient)
        assert client.api_key == "custom-key"
        assert client.base_url == variables.get("endpoint", url)
        assert client.model == "gpt-4"
        assert client.llm_provider == expected_provider
        assert ("HTTP-Referer" in client.default_headers) == (expected_provider == "openrouter")


class TestLlmNodeLLMConfig:
    @pytest.mark.parametrize("use_variables", [False, True], ids=["typed", "dict"])
    async def test_runner_creates_configured_client(
        self, di: FlowsDi, unique_id: str, use_variables: bool,
    ) -> None:
        supplied = NodeLLMConfig(
            model="gpt-4-turbo", temperature=0.5, provider="bothub", api_key="node-key",
            base_url="https://bothub.chat/api/v2/openai/v1", max_tokens=777,
        )
        node = NodeConfig(
            node_id="test_node", node_type=NodeType.LLM_NODE, name="Test", prompt="Test", llm=supplied,
        )
        if use_variables:
            node = NodeConfig.model_validate({
                **node.model_dump(mode="json"),
                "llm": {
                    "model": "claude-3", "temperature": 0.7, "provider": "openrouter",
                    "api_key": "@var:my_key", "base_url": "@var:my_url", "max_tokens": 555,
                },
            })
        state = ExecutionState(
            task_id=f"task-{unique_id}", context_id=f"ctx-{unique_id}", user_id="test-user",
            session_id=f"test:{unique_id}",
            variables={"my_key": "variable-key", "my_url": "https://openrouter.ai/api/v1"},
        )
        deps = di.node_constructor
        runner = LlmNodeRunner(
            node_config=node, tools=[], llm=None, prompt="Test", workflow_runtime=deps.workflow_runtime,
            crm_client=deps.crm_client, text_transform_service=deps.text_transform_service,
            llm_runtime=deps.llm_runtime, llm_models_service=deps.llm_models_service,
            image_gen=get_settings().image_gen, emitter_factory=deps.emitter_factory,
            redis_client=deps.redis_client, tool_registry=di.tool_registry,
        )
        clear_context()
        effective = await resolve_effective_llm_config_for_node(
            node, state.llm_selection, llm_models_service=deps.llm_models_service,
        )
        with transport_mode():
            client, limit = runner._resolve_llm_client(state, effective_llm=effective)
        assert isinstance(client, LLMClient)
        assert client.model == ("claude-3" if use_variables else "gpt-4-turbo")
        assert client.temperature == (0.7 if use_variables else 0.5)
        assert client.llm_provider == ("openrouter" if use_variables else "bothub")
        assert client.api_key == ("variable-key" if use_variables else "node-key")
        assert client.base_url == ("https://openrouter.ai/api/v1" if use_variables else supplied.base_url)
        assert client.max_tokens == limit == (555 if use_variables else 777)
        assert client.billing.cost_origin == effective.cost_origin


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


@pytest.mark.network
@pytest.mark.timeout(120)
class TestLLMModelsServiceRealAPI:
    """
    Реальные тесты синхронизации моделей от провайдеров.
    Ходят к настоящим API endpoint'ам.
    """

    @pytest.mark.asyncio
    async def test_fetch_bothub_models_real_api(self, di: FlowsDi) -> None:
        """
        Реальный запрос к BotHub API для получения списка моделей.
        Использует endpoint: https://bothub.chat/api/v2/model/list?children=1
        """
        from apps.flows.config import get_settings

        settings = get_settings()
        assert settings.llm.bothub and settings.llm.bothub.api_key, (
            "BotHub API key не настроен в конфиге"
        )

        service = di.llm_models_service

        try:
            models = await service.fetch_models_by_provider("bothub")
        except AIProviderAdapterError as exc:
            if exc.status_code in (401, 403):
                raise AssertionError(
                    "BotHub API отклонил запрос (неверный или отозванный ключ, ограничение доступа)"
                ) from exc
            raise

        # BotHub должен вернуть список моделей
        assert isinstance(models, list)
        assert len(models) > 0, "BotHub должен вернуть хотя бы одну модель"

        # Проверяем что все элементы - строки
        for model_id in models:
            assert isinstance(model_id, str)
            assert len(model_id) > 0

        print(f"BotHub вернул {len(models)} моделей")
        print(f"Примеры моделей: {models[:5]}")

    @pytest.mark.asyncio
    async def test_fetch_openrouter_models_real_api(self, di: FlowsDi) -> None:
        """
        Реальный запрос к OpenRouter API для получения списка моделей.
        Использует endpoint: {base_url}/models
        """
        from apps.flows.config import get_settings

        settings = get_settings()
        assert settings.llm.openrouter and settings.llm.openrouter.api_key, (
            "OpenRouter API key не настроен в конфиге"
        )

        service = di.llm_models_service

        try:
            models = await service.fetch_models_by_provider("openrouter")
        except AIProviderAdapterError as exc:
            if exc.status_code in (401, 403):
                pytest.skip(
                    "OpenRouter API отклонил запрос (неверный или отозванный ключ, ограничение доступа)"
                )
            raise

        # OpenRouter должен вернуть список моделей
        assert isinstance(models, list)
        assert len(models) > 0, "OpenRouter должен вернуть хотя бы одну модель"

        # Проверяем что все элементы - строки
        for model_id in models:
            assert isinstance(model_id, str)
            assert len(model_id) > 0

        # Проверяем что есть известные модели (примеры)
        model_ids_lower = [m.lower() for m in models]
        has_gpt = any("gpt" in m for m in model_ids_lower)
        has_claude = any("claude" in m for m in model_ids_lower)

        assert has_gpt or has_claude, "OpenRouter должен содержать GPT или Claude модели"

        print(f"OpenRouter вернул {len(models)} моделей")
        print(f"Примеры моделей: {models[:5]}")

    @pytest.mark.asyncio
    async def test_fetch_openai_models_real_api(self, di: FlowsDi) -> None:
        """
        Реальный запрос к OpenAI API для получения списка моделей.
        Использует endpoint: {base_url}/models
        """
        from apps.flows.config import get_settings

        settings = get_settings()
        if not (settings.llm.openai and settings.llm.openai.api_key):
            pytest.skip("OpenAI не настроен: в LLMConfig нет openai или api_key")

        service = di.llm_models_service

        models = await service.fetch_models_by_provider("openai")

        # OpenAI должен вернуть список моделей
        assert isinstance(models, list)
        assert len(models) > 0, "OpenAI должен вернуть хотя бы одну модель"

        # Проверяем что все элементы - строки
        for model_id in models:
            assert isinstance(model_id, str)
            assert len(model_id) > 0

        # Проверяем что есть известные модели OpenAI
        model_ids_lower = [m.lower() for m in models]
        has_gpt = any("gpt" in m for m in model_ids_lower)
        has_davinci = any("davinci" in m for m in model_ids_lower)
        has_whisper = any("whisper" in m for m in model_ids_lower)
        has_embedding = any("embedding" in m for m in model_ids_lower)

        assert has_gpt or has_davinci or has_whisper or has_embedding, (
            "OpenAI должен содержать GPT, Davinci, Whisper или Embedding модели"
        )

        print(f"OpenAI вернул {len(models)} моделей")
        print(f"Примеры моделей: {models[:10]}")

    @pytest.mark.asyncio
    async def test_sync_models_saves_correct_provider(self, di: FlowsDi) -> None:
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
            try:
                probe_service = di.llm_models_service
                _ = await probe_service.fetch_models_by_provider("openrouter")
            except AIProviderAdapterError as exc:
                if exc.status_code in (401, 403):
                    pytest.skip(
                        "OpenRouter API отклонил запрос (неверный или отозванный ключ, ограничение доступа)"
                    )
                raise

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
    async def test_sync_all_providers_real_api(self, di: FlowsDi) -> None:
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

        service = di.llm_models_service

        # Синхронизируем ВСЕ провайдеры
        results = await service.sync_all_providers()

        assert isinstance(results, dict)
        total = sum(results.values())
        assert total > 0, "Должны синхронизироваться модели хотя бы от одного провайдера"

        # Репозиторий только upsert; записи снятые с API не удаляются — в БД может быть больше строк.
        for provider, count in results.items():
            if count > 0:
                models = await AIModelRecord.list_unordered_by_provider(provider)
                assert len(models) >= count, (
                    f"В БД должно быть не меньше моделей {provider}, чем синхронизировано"
                )

    @pytest.mark.asyncio
    async def test_bothub_models_response_structure(self, di: FlowsDi) -> None:
        """
        Тест структуры ответа от BotHub API.
        Проверяем что парсим response правильно.
        """
        from apps.flows.config import get_settings

        settings = get_settings()
        assert settings.llm.bothub and settings.llm.bothub.api_key, (
            "BotHub API key не настроен в конфиге"
        )

        service = di.llm_models_service
        records = await service.discover_model_records_by_provider("bothub")

        assert records, "Должны извлечь хотя бы одну модель"
        assert all(record.provider == "bothub" for record in records)
        assert all(record.model_id.strip() for record in records)
        print(
            f"Извлечено {len(records)} моделей: {[record.model_id for record in records[:10]]}..."
        )


class TestLLMTransportYandex:
    @pytest.mark.parametrize(
        ("custom", "platform_folder", "selected_folder", "expected"),
        [
            (False, "platform-folder", None, "platform-folder"),
            (False, "", None, None),
            (True, "platform-folder", "user-folder", "user-folder"),
            (True, "platform-folder", None, "platform-folder"),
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
                    provider="yandex" if custom else None, base_url=url if custom else None,
                    api_key="user-key" if custom else None, folder_id=selected_folder,
                )
            assert isinstance(client, LLMClient)
            return client

        if expected is None:
            with pytest.raises(ValueError, match="folder_id"):
                _ = create()
            return
        client = create()
        assert client.base_url == url
        assert client.default_headers["x-folder-id"] == expected
        assert client.default_headers["Authorization"] == ("Api-Key user-key" if custom else "Api-Key platform-key")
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
            ("github", "https://models.github.ai/inference"),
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
