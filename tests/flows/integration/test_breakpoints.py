"""
Интеграционные тесты для Breakpoints.

Проверяют что breakpoints работают корректно для различных типов агентов:
- example_react: ReAct агент с tools и субагентами
- example_graph: Графовый flow с function нодами и условными переходами

ВАЖНО:
- Breakpoints аналогичны interrupt (ask_user), но:
  1. Срабатывают ПЕРЕД выполнением ноды
  2. Сохраняют полный projection snapshot
  3. Продолжение выполнения через continue (не через новый content)
- Единственный мок - MockLLM
- Все остальное реальное: state, flow, nodes, tools
"""


import pytest

from apps.flows.di import FlowsDi
from core.context import require_context
from core.types import require_json_object
from tests.flows._flow_ui_session import a2a_send, text_message
from tests.flows._flow_versions import persist_owned_flow
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.code_flow import code_pipeline
from tests.flows.fixtures.state import workflow_state
from tests.flows.fixtures.taskiq import QueuedFlows, QueuedSession


class TestBreakpointsReactAgent:
    """Тесты breakpoints для example_react ReAct агента."""

    @pytest.mark.asyncio
    async def test_breakpoint_stops_at_entry_node(self, di, example_react, mock_llm_with_queue):
        """
        Breakpoint на entry ноде останавливает выполнение ПЕРЕД её запуском.

        Сценарий:
        1. Устанавливаем breakpoint на "main" (entry)
        2. Запускаем агента
        3. Проверяем что выполнение остановилось БЕЗ вызова LLM
        4. state.breakpoint_hit == "main"
        5. state.breakpoint_state содержит snapshot
        """
        mock_llm_with_queue(["Это не должно появиться"])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_react",
            content="Привет!",
            breakpoints={"main": True},
        )
        result = await run_flow(di=di, flow=example_react, state=state)
        assert result.breakpoint_hit == "main", (
            f"Breakpoint должен сработать на 'main', но breakpoint_hit={result.breakpoint_hit}"
        )
        assert result.breakpoint_state is not None, "breakpoint_state должен содержать snapshot"
        assert result.breakpoint_state.get("content") == "Привет!", (
            "Snapshot должен содержать исходный content"
        )
        assert result.current_nodes == ["main"], (
            f"current_nodes должен быть ['main'], но {result.current_nodes}"
        )
        assert result.response is None, "Response должен быть None - LLM не вызывался"

    @pytest.mark.asyncio
    async def test_breakpoint_preserves_state_for_inspection(self, di, example_react, mock_llm_with_queue):
        """
        Breakpoint сохраняет полный projection snapshot для инспекции.

        Проверяем что все поля доступны в breakpoint_state.
        """
        mock_llm_with_queue([])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_react",
            unique_id="bp-1",
            content="Тестовое сообщение",
            variables={"custom_var": "custom_value"},
            breakpoints={"main": True},
        )
        result = await run_flow(di=di, flow=example_react, state=state)
        snapshot = result.breakpoint_state
        assert snapshot is not None
        assert snapshot["task_id"] == "task-bp-1"
        assert snapshot["context_id"] == "context-bp-1"
        assert snapshot["user_id"] == require_context().user.user_id
        assert snapshot["content"] == "Тестовое сообщение"
        assert require_json_object(snapshot["variables"])["custom_var"] == "custom_value"
        assert require_json_object(snapshot["breakpoints"])["main"] is True

    @pytest.mark.asyncio
    async def test_continue_after_breakpoint_resumes_execution(self, di, example_react, mock_llm_with_queue):
        """
        После breakpoint можно продолжить выполнение.

        Сценарий:
        1. Breakpoint на "main"
        2. Выполняем - останавливаемся
        3. Продолжаем - breakpoint_hit сбрасывается автоматически при повторном выполнении
        4. Агент выполняется и возвращает ответ

        ВАЖНО: breakpoint_hit НЕ очищается вручную.
        Логика _check_breakpoint видит что breakpoint_hit == node_id,
        значит мы продолжаем после breakpoint и пропускает проверку.
        """
        mock_llm_with_queue(["Привет! Я ваш ассистент."])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_react",
            content="Привет!",
            breakpoints={"main": True},
        )
        result = await run_flow(di=di, flow=example_react, state=state)
        assert result.breakpoint_hit == "main"
        result.breakpoint_state = None
        final_result = await run_flow(di=di, flow=example_react, state=result)
        assert final_result.response is not None, "После continue агент должен вернуть response"
        assert (
            "ассистент" in final_result.response.lower()
            or "привет" in final_result.response.lower()
        ), f"Response должен содержать ответ агента: {final_result.response}"
        assert final_result.breakpoint_hit is None

    @pytest.mark.asyncio
    async def test_breakpoint_with_tool_call(self, di, example_react, mock_llm_with_queue):
        """
        Breakpoint работает вместе с tool calls.

        Сценарий:
        1. Агент вызывает calculator
        2. Возвращает финальный ответ
        3. Breakpoint на entry останавливает ДО всего этого
        """
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "10 + 5"}},
                "Результат: 15",
            ]
        )
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_react",
            content="Сколько будет 10 + 5?",
            breakpoints={"main": True},
        )
        result = await run_flow(di=di, flow=example_react, state=state)
        assert result.breakpoint_hit == "main"
        assert result.response is None
        assert "calculator" not in result.tool_results

    @pytest.mark.asyncio
    async def test_breakpoint_and_interrupt_are_independent(
        self, di, example_react, mock_llm_with_queue, sync_tools
    ):
        """
        Breakpoint и interrupt (ask_user) - независимые механизмы.

        Сценарий:
        1. Breakpoint на main
        2. Continue (breakpoint_hit остаётся для сигнала continue)
        3. Агент вызывает ask_user - interrupt
        4. Проверяем что оба механизма работают корректно
        """
        mock_llm_with_queue(
            [{"type": "tool_call", "tool": "ask_user", "args": {"question": "Как вас зовут?"}}]
        )
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_react",
            content="Начать",
            breakpoints={"main": True},
        )
        result = await run_flow(di=di, flow=example_react, state=state)
        assert result.breakpoint_hit == "main"
        assert result.interrupt is None, "Interrupt не должен быть до continue"
        result.breakpoint_state = None
        result = await run_flow(di=di, flow=example_react, state=result)
        assert result.interrupt is not None, "Должен быть interrupt от ask_user"
        assert "зовут" in result.interrupt.question.lower()
        assert result.breakpoint_hit is None, "breakpoint_hit должен быть None после interrupt"


@pytest.mark.sandbox_vm
class TestBreakpointsGraphAgent:
    """Тесты breakpoints для example_graph графового flow."""

    @pytest.mark.asyncio
    async def test_breakpoint_on_classifier_function_node(self, di, example_graph, mock_llm_with_queue):
        """
        Breakpoint на function ноде (classifier) останавливает выполнение.

        classifier - function нода которая определяет route.
        """
        mock_llm_with_queue([])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_graph",
            content="Хочу узнать про мой заказ",
            breakpoints={"classifier": True},
        )
        result = await run_flow(di=di, flow=example_graph, state=state)
        assert result.breakpoint_hit == "classifier"
        assert result.current_nodes == ["classifier"]
        assert result.get("route") is None

    @pytest.mark.asyncio
    async def test_breakpoint_after_classifier_on_processor(self, di, example_graph, mock_llm_with_queue):
        """
        Breakpoint на order_processor после classifier.

        Сценарий:
        1. classifier выполняется, устанавливает route='order'
        2. breakpoint на order_processor останавливает выполнение
        3. Проверяем что route установлен, но LLM не вызван
        """
        mock_llm_with_queue(["Не должно появиться"])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_graph",
            content="Хочу узнать про мой заказ",
            breakpoints={"order_processor": True},
        )
        result = await run_flow(di=di, flow=example_graph, state=state)
        assert result.get("route") == "order", (
            f"route должен быть 'order', но {result.get('route')}"
        )
        assert result.breakpoint_hit == "order_processor"
        assert result.current_nodes == ["order_processor"]
        assert result.response is None

    @pytest.mark.asyncio
    async def test_breakpoint_on_formatter_after_processor(self, di, example_graph, mock_llm_with_queue):
        """
        Breakpoint на formatter после order_processor.

        Сценарий:
        1. classifier -> order -> order_total -> breakpoint на formatter
        2. Проверяем что order_processor выполнился, но formatter нет
        """
        mock_llm_with_queue(["Ваш заказ ORD-12345 в обработке."])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_graph",
            content="Где мой заказ?",
            breakpoints={"formatter": True},
        )
        result = await run_flow(di=di, flow=example_graph, state=state)
        assert result.get("route") == "order"
        assert result.response is not None, "order_processor должен вернуть response"
        assert result.breakpoint_hit == "formatter"
        assert result.get("processed") is None

    @pytest.mark.asyncio
    async def test_continue_graph_after_breakpoint(self, di, example_graph, mock_llm_with_queue):
        """
        После breakpoint граф продолжает выполнение.

        Сценарий:
        1. Breakpoint на formatter
        2. Continue (breakpoint_hit остаётся как сигнал)
        3. formatter выполняется, добавляет prefix и processed=True
        """
        mock_llm_with_queue(["Ваш заказ ORD-12345 в обработке."])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_graph",
            content="Где мой заказ?",
            breakpoints={"formatter": True},
        )
        result = await run_flow(di=di, flow=example_graph, state=state)
        assert result.breakpoint_hit == "formatter"
        assert result.get("processed") is None
        result.breakpoint_state = None
        final_result = await run_flow(di=di, flow=example_graph, state=result)
        assert final_result.get("processed") is True
        response = final_result.get("response")
        assert isinstance(response, str) and "[ORDER]" in response, (
            f"Response должен содержать [ORDER] prefix: {final_result.get('response')}"
        )

    @pytest.mark.asyncio
    async def test_multiple_breakpoints_sequential(self, di, example_graph, mock_llm_with_queue):
        """
        Несколько breakpoints срабатывают последовательно.

        Сценарий:
        1. Breakpoint на classifier
        2. Continue -> classifier выполняется -> breakpoint на order_processor
        3. Continue -> order_processor выполняется -> breakpoint на formatter
        4. Continue -> formatter выполняется -> завершение

        ВАЖНО: breakpoint_hit НЕ очищается вручную!
        При продолжении логика видит breakpoint_hit == текущая нода,
        пропускает проверку, выполняет ноду, и переходит к следующей.
        """
        mock_llm_with_queue(["Ваш заказ обрабатывается."])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_graph",
            content="Хочу узнать про заказ",
            breakpoints={"classifier": True, "order_processor": True, "formatter": True},
        )
        result = await run_flow(di=di, flow=example_graph, state=state)
        assert result.breakpoint_hit == "classifier"
        result.breakpoint_state = None
        result = await run_flow(di=di, flow=example_graph, state=result)
        assert result.breakpoint_hit == "order_processor", (
            f"После continue с classifier должен быть breakpoint на order_processor, но {result.breakpoint_hit}"
        )
        assert result.get("route") == "order"
        result.breakpoint_state = None
        result = await run_flow(di=di, flow=example_graph, state=result)
        assert result.breakpoint_hit == "formatter", (
            f"После continue с order_processor должен быть breakpoint на formatter, но {result.breakpoint_hit}"
        )
        assert result.response is not None
        result.breakpoint_state = None
        final_result = await run_flow(di=di, flow=example_graph, state=result)
        assert final_result.breakpoint_hit is None
        assert final_result.get("processed") is True

    @pytest.mark.asyncio
    async def test_breakpoint_on_complaint_route(self, di, example_graph, mock_llm_with_queue):
        """
        Breakpoint на complaint_processor при маршруте complaint.
        """
        mock_llm_with_queue(["Ваша жалоба CMP-67890 зарегистрирована."])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_graph",
            content="У меня жалоба на сервис",
            breakpoints={"complaint_processor": True},
        )
        result = await run_flow(di=di, flow=example_graph, state=state)
        assert result.get("route") == "complaint"
        assert result.breakpoint_hit == "complaint_processor"
        assert result.response is None


class TestBreakpointsStateManagement:
    """Тесты управления state для breakpoints."""

    @pytest.mark.asyncio
    async def test_breakpoint_state_snapshot_is_immutable(self, di, example_react, mock_llm_with_queue):
        """
        Projection snapshot в breakpoint_state не меняется после continue.
        """
        mock_llm_with_queue(["Ответ агента"])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_react",
            content="Оригинальный контент",
            breakpoints={"main": True},
        )
        result = await run_flow(di=di, flow=example_react, state=state)
        assert result.breakpoint_state is not None
        snapshot_content = result.breakpoint_state["content"]
        assert snapshot_content == "Оригинальный контент"
        result.content = "Изменённый контент"
        assert result.breakpoint_state["content"] == "Оригинальный контент"

    @pytest.mark.asyncio
    async def test_disabled_breakpoint_does_not_stop(self, di, example_react, mock_llm_with_queue):
        """
        Отключённый breakpoint (False) не останавливает выполнение.
        """
        mock_llm_with_queue(["Нормальный ответ"])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_react",
            content="Привет",
            breakpoints={"main": False},
        )
        result = await run_flow(di=di, flow=example_react, state=state)
        assert result.breakpoint_hit is None
        assert result.breakpoint_state is None
        assert result.response is not None

    @pytest.mark.asyncio
    async def test_empty_breakpoints_does_not_affect_execution(self, di, example_react, mock_llm_with_queue):
        """
        Пустой dict breakpoints не влияет на выполнение.
        """
        mock_llm_with_queue(["Обычный ответ"])
        state = workflow_state(
            user_id=require_context().user.user_id,
            flow_id="example_react",
            content="Тест",
            breakpoints={},
        )
        result = await run_flow(di=di, flow=example_react, state=state)
        assert result.breakpoint_hit is None
        assert result.response is not None


@pytest.mark.real_taskiq
@pytest.mark.asyncio
class TestBreakpointsAPIIntegration:
    @pytest.fixture
    async def setup_breakpoint_flow(self, di: FlowsDi, unique_id: str) -> str:
        config = code_pipeline(
            f"bp_api_test_{unique_id}", step1="state['step1_done'] = True",
            step2="state['step2_done'] = True\nstate['response'] = 'All done'",
        )
        await persist_owned_flow(di, config)
        return config.flow_id

    @pytest.fixture
    def breakpoint_session(self, queued_flows: QueuedFlows, setup_breakpoint_flow: str) -> QueuedSession:
        return queued_flows.session(setup_breakpoint_flow, metadata={"breakpoints": {"step2": True}}, timeout=30)

    async def test_breakpoint_via_taskiq_stops_execution(self, breakpoint_session: QueuedSession) -> None:
        result = await breakpoint_session.send("Start")
        assert result["task_state"] == "input-required", result
        assert result["breakpoint_hit"] == "step2"

    async def test_continue_after_breakpoint_via_taskiq(self, breakpoint_session: QueuedSession) -> None:
        first = await breakpoint_session.send("Start")
        assert first["task_state"] == "input-required", first
        assert first["breakpoint_hit"] == "step2"
        result = await breakpoint_session.send("")
        assert result["task_state"] == "completed"
        response = result["response"]
        assert isinstance(response, str) and "All done" in response

    @pytest.mark.sandbox_vm
    @pytest.mark.usefixtures("taskiq_worker")
    async def test_breakpoint_on_entry_node_via_api(self, client, setup_breakpoint_flow, unique_id):
        """
        Breakpoint на entry ноде останавливает выполнение ДО любой логики.
        """
        flow_id = setup_breakpoint_flow
        context_id = f"api-bp-entry-{unique_id}"
        data = await a2a_send(
            client,
            flow_id=flow_id,
            message=text_message(context_id=context_id, text='Test'),
            metadata={'breakpoints': {'step1': True}},
        )
        assert require_json_object(data["status"])["state"] == "TASK_STATE_INPUT_REQUIRED", (
            f"Expected TASK_STATE_INPUT_REQUIRED for breakpoint on tasks API wire, got: {data['status']}"
        )

    async def test_no_breakpoint_completes_normally(
        self, queued_flows: QueuedFlows, setup_breakpoint_flow: str,
    ) -> None:
        result = await queued_flows.session(setup_breakpoint_flow, metadata={}, timeout=30).send("Start")
        assert result["task_state"] == "completed"
        response = result["response"]
        assert isinstance(response, str) and "All done" in response
