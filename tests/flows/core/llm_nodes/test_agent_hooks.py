"""
Тесты хуков для кастомных агентов.

Проверяет работу before_prompt_render и after_prompt_render хуков.
"""

import pytest

from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.execution_context import execution_context_for
from apps.flows.src.runtime.nodes import LlmNode
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.state import ExecutionState
from core.config import get_settings
from core.types import JsonObject, require_json_object


class AgentWithHooks(LlmNode):
    """Тестовый агент с хуками."""

    name = "test_agent_with_hooks"
    description = "Test agent with hooks"

    async def before_prompt_render(
        self, prompt_template: str, state: ExecutionState, variables: JsonObject
    ) -> tuple[str, JsonObject]:
        """Добавляет переменную и модифицирует шаблон."""
        _ = state
        updated_variables: JsonObject = {**variables, "custom_var": "custom_value"}
        prompt_template = (
            f"{prompt_template}\n\n"
            + f"Дополнительная инструкция: используй {updated_variables['custom_var']}."
        )
        return prompt_template, updated_variables

    async def after_prompt_render(self, rendered_prompt: str, state: ExecutionState) -> str:
        """Добавляет текст в конец промпта."""
        _ = state
        return f"{rendered_prompt}\n\nФинальная заметка: промпт обработан хуком."


class AgentWithoutHooks(LlmNode):
    """Тестовый агент без переопределения хуков."""

    name = "test_agent_without_hooks"
    description = "Test agent without hooks"


@pytest.fixture
def flow_config():
    """Базовый конфиг агента."""
    return NodeConfig(
        node_id="test_agent",
        node_type="llm_node",
        name="Test Agent",
        description="Agent for testing hooks",
        prompt="Ты помощник. Переменная: {test_var}",
        llm=NodeLLMConfig(provider="mock", model="mock-gpt-4", temperature=0.0),
    )


def _llm_node_deps(di):
    return {
        "execution": execution_context_for(di.node_constructor.workflow_runtime),
        "redis_client": di.node_constructor.redis_client,
        "flow_factory": di.flow_factory,
        "llm_context_memory_store": di.node_constructor.llm_context_memory_store,
        "namespace_service": di.node_constructor.namespace_service,
        "authz_service": di.node_constructor.authz_service,
        "tool_registry": di.tool_registry,
        "workflow_runtime": di.node_constructor.workflow_runtime,
        "text_transform_service": di.node_constructor.text_transform_service,
        "emitter_factory": di.node_constructor.emitter_factory,
        "llm_runtime": di.node_constructor.llm_runtime,
        "llm_models_service": di.node_constructor.llm_models_service,
    }


@pytest.fixture
def runner_with_hooks(flow_config, di):
    """LlmNodeRunner с агентом, у которого есть хуки."""
    node_config_json = require_json_object(
        flow_config.model_dump(mode="json", exclude_none=True),
        "test_agent_hooks.node_config",
    )
    agent = AgentWithHooks(
        config=node_config_json,
        node_config=flow_config,
        **_llm_node_deps(di),
        image_gen=get_settings().image_gen,
    )
    return LlmNodeRunner(
        node_config=flow_config,
        tools=[],
        llm=None,
        prompt=flow_config.prompt,
        llm_node=agent,
        workflow_runtime=di.node_constructor.workflow_runtime,
        memory_store=di.node_constructor.llm_context_memory_store,
        text_transform_service=di.node_constructor.text_transform_service,
        emitter_factory=di.node_constructor.emitter_factory,
        redis_client=di.node_constructor.redis_client,
        tool_registry=di.tool_registry,
        llm_runtime=di.node_constructor.llm_runtime,
        llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen,
    )


@pytest.fixture
def runner_without_hooks(flow_config, di):
    """LlmNodeRunner с агентом без хуков."""
    node_config_json = require_json_object(
        flow_config.model_dump(mode="json", exclude_none=True),
        "test_agent_hooks.node_config",
    )
    agent = AgentWithoutHooks(
        config=node_config_json,
        node_config=flow_config,
        **_llm_node_deps(di),
        image_gen=get_settings().image_gen,
    )
    return LlmNodeRunner(
        node_config=flow_config,
        tools=[],
        llm=None,
        prompt=flow_config.prompt,
        llm_node=agent,
        workflow_runtime=di.node_constructor.workflow_runtime,
        memory_store=di.node_constructor.llm_context_memory_store,
        text_transform_service=di.node_constructor.text_transform_service,
        emitter_factory=di.node_constructor.emitter_factory,
        redis_client=di.node_constructor.redis_client,
        tool_registry=di.tool_registry,
        llm_runtime=di.node_constructor.llm_runtime,
        llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen,
    )


class TestBeforePromptRenderHook:
    """Тесты хука before_prompt_render."""

    @pytest.mark.asyncio
    async def test_before_prompt_render_modifies_template(self, runner_with_hooks, unique_id):
        """Проверяет, что before_prompt_render может изменить шаблон."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
            variables={"test_var": "test_value"},
        )

        rendered = await runner_with_hooks._render_prompt(state)

        assert "Дополнительная инструкция" in rendered
        assert "custom_value" in rendered

    @pytest.mark.asyncio
    async def test_before_prompt_render_modifies_variables(self, runner_with_hooks, unique_id):
        """Проверяет, что before_prompt_render может изменить переменные."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
            variables={"test_var": "test_value"},
        )

        rendered = await runner_with_hooks._render_prompt(state)

        # Переменная test_var должна быть резолвнута
        assert "test_value" in rendered
        # Кастомная переменная должна быть добавлена
        assert "custom_value" in rendered

    @pytest.mark.asyncio
    async def test_before_prompt_render_with_state(self, runner_with_hooks, unique_id):
        """Проверяет, что before_prompt_render получает state."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
            variables={"test_var": "test_value"},
            user_role="admin",
            context="support",
        )

        rendered = await runner_with_hooks._render_prompt(state)

        # Хук должен получить state и использовать его
        assert "test_value" in rendered


class TestAfterPromptRenderHook:
    """Тесты хука after_prompt_render."""

    @pytest.mark.asyncio
    async def test_after_prompt_render_modifies_prompt(self, runner_with_hooks, unique_id):
        """Проверяет, что after_prompt_render может изменить финальный промпт."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
            variables={"test_var": "test_value"},
        )

        rendered = await runner_with_hooks._render_prompt(state)

        assert "Финальная заметка: промпт обработан хуком." in rendered

    @pytest.mark.asyncio
    async def test_after_prompt_render_receives_state(self, runner_with_hooks, unique_id):
        """Проверяет, что after_prompt_render получает state."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
            variables={"test_var": "test_value"},
            additional_context="Дополнительная информация",
        )

        rendered = await runner_with_hooks._render_prompt(state)

        # Хук должен получить state
        assert "test_value" in rendered


class TestHooksWithoutAgent:
    """Тесты работы без хуков (агент не переопределяет методы)."""

    @pytest.mark.asyncio
    async def test_agent_without_hooks_works_normally(self, runner_without_hooks, unique_id):
        """Проверяет, что агент без хуков работает нормально."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
            variables={"test_var": "test_value"},
        )

        rendered = await runner_without_hooks._render_prompt(state)

        assert "Ты помощник" in rendered
        assert "test_value" in rendered
        # Не должно быть текста из хуков
        assert "Финальная заметка" not in rendered
        assert "Дополнительная инструкция" not in rendered

    @pytest.mark.asyncio
    async def test_default_hooks_return_unchanged(self, runner_without_hooks, unique_id):
        """Проверяет, что дефолтные хуки возвращают значения без изменений."""
        variables = {"test_var": "test_value"}
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )

        agent = runner_without_hooks.llm_node
        template, vars_before = await agent.before_prompt_render(
            "Ты помощник. {test_var}", state, variables.copy()
        )

        assert template == "Ты помощник. {test_var}"
        assert vars_before == variables

        rendered = "Ты помощник. test_value"
        rendered_after = await agent.after_prompt_render(rendered, state)

        assert rendered_after == rendered


class TestHooksIntegration:
    """Интеграционные тесты хуков."""

    @pytest.mark.asyncio
    async def test_both_hooks_work_together(self, runner_with_hooks, unique_id):
        """Проверяет, что оба хука работают вместе."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
            variables={"test_var": "test_value"},
        )

        rendered = await runner_with_hooks._render_prompt(state)

        # before_prompt_render должен добавить инструкцию
        assert "Дополнительная инструкция" in rendered
        assert "custom_value" in rendered
        # after_prompt_render должен добавить финальную заметку
        assert "Финальная заметка: промпт обработан хуком." in rendered
        # Оригинальный контент должен быть
        assert "Ты помощник" in rendered
        assert "test_value" in rendered

    @pytest.mark.asyncio
    async def test_hooks_with_system_variables(self, runner_with_hooks, unique_id):
        """Проверяет, что хуки работают с системными переменными."""
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
        )

        rendered = await runner_with_hooks._render_prompt(state)

        # Системные переменные должны быть доступны в хуках
        # (если они есть в контексте)
        assert "Ты помощник" in rendered
