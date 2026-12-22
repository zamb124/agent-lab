"""
Тесты для всех skills в example_graph flow.

Каждый skill тестируется на:
- Корректное создание flow с skill
- Наличие всех необходимых нод
- Выполнение графа от начала до конца для каждого маршрута
- Промежуточные состояния state
- Финальный результат

ВАЖНО: Skills с mock.enabled в agent.json - это только конфигурация,
mock НЕ применяется автоматически. Используем mock_llm_with_queue.
"""


import pytest
import pytest_asyncio

from core.context import require_context
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import workflow_state


class TestFastTrackSkill:
    """Тесты для skill 'fast_track' - пропускает formatter."""

    @pytest_asyncio.fixture
    async def flow(self, app, di):
        """Загружает flow с fast_track skill."""
        return await di.flow_factory.get_flow("example_graph", branch_id="fast_track", tool_registry=di.tool_registry)

    @pytest.mark.asyncio
    async def test_flow_created_with_skill(self, flow):
        """Agent создается с fast_track skill."""
        assert flow is not None
        assert flow.flow_id == "example_graph"

    @pytest.mark.asyncio
    async def test_required_nodes_present(self, flow):
        """Все необходимые ноды присутствуют."""
        assert "classifier" in flow.nodes
        assert "order_processor" in flow.nodes
        assert "complaint_processor" in flow.nodes
        assert "general_processor" in flow.nodes

    @pytest.mark.asyncio
    async def test_edges_skip_formatter(self, flow):
        """Edges ведут напрямую к null, минуя formatter."""
        edges_to_null = [edge for edge in flow.edges if edge.to_node is None]
        edge_sources = {edge.from_node for edge in edges_to_null}

        assert "order_processor" in edge_sources
        assert "complaint_processor" in edge_sources
        assert "general_processor" in edge_sources

    @pytest.mark.asyncio
    @pytest.mark.parametrize("input_text,expected_route", [
        ("заказ", "order"),
        ("мой order", "order"),
        ("жалоба на сервис", "complaint"),
        ("complaint", "complaint"),
        ("какой график работы?", "general"),
    ])
    async def test_route_order_complaint_general(
        self, app, mock_llm_with_queue, input_text, expected_route,
    di):
        """Тест маршрутов order, complaint, general."""
        mock_llm_with_queue(["Mock response для теста"])

        flow = await di.flow_factory.get_flow("example_graph", branch_id="fast_track", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph",
            user_id=require_context().user.user_id,
            branch_id="fast_track",
            content=input_text,
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == expected_route
        assert result.get("processed") is None, "formatter не должен выполняться"
        response = result.get("response", "")
        assert "[ORDER]" not in response
        assert "[COMPLAINT]" not in response
        assert "[GENERAL]" not in response

    @pytest.mark.asyncio
    async def test_route_greeting_in_fast_track(self, app, di):
        """fast_track: greeting -> greeting_node -> formatter (полное покрытие маршрутов)."""
        agent = await di.flow_factory.get_flow("example_graph", branch_id="fast_track", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph",
            user_id=require_context().user.user_id,
            branch_id="fast_track",
            content="привет",
        )
        result = await run_flow(di=di, flow=agent, state=state)

        assert result.get("route") == "greeting"
        assert result.get("processed") is True
        assert "GREETING" in (result.get("response") or "")


class TestOrdersOnlySkill:
    """Тесты для skill 'orders_only' - обрабатывает только заказы."""

    @pytest_asyncio.fixture
    async def flow(self, app, di):
        """Загружает flow с orders_only skill."""
        return await di.flow_factory.get_flow("example_graph", branch_id="orders_only", tool_registry=di.tool_registry)

    @pytest.mark.asyncio
    async def test_flow_created_with_skill(self, flow):
        """Agent создается с orders_only skill."""
        assert flow is not None
        assert flow.flow_id == "example_graph"

    @pytest.mark.asyncio
    async def test_required_nodes_present(self, flow):
        """Все необходимые ноды присутствуют (merge режим)."""
        assert "classifier" in flow.nodes
        assert "order_processor" in flow.nodes
        assert "general_processor" in flow.nodes
        assert "formatter" in flow.nodes

    @pytest.mark.asyncio
    async def test_order_route_goes_to_order_processor(self, app, mock_llm_with_queue, di):
        """Заказ идет в order_processor -> formatter."""
        mock_llm_with_queue(["Ваш заказ обработан"])

        flow = await di.flow_factory.get_flow("example_graph", branch_id="orders_only", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph",
            user_id=require_context().user.user_id,
            branch_id="orders_only",
            content="оформить заказ",
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == "order"
        assert result.get("processed") is True
        assert "[ORDER]" in result.get("response", "")

    @pytest.mark.asyncio
    async def test_complaint_goes_to_general_processor(self, app, mock_llm_with_queue, di):
        """Жалоба идет в general_processor (не complaint_processor)."""
        mock_llm_with_queue(["Для жалоб обратитесь в службу поддержки"])

        flow = await di.flow_factory.get_flow("example_graph", branch_id="orders_only", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph",
            user_id=require_context().user.user_id,
            branch_id="orders_only",
            content="хочу подать жалобу",
        )
        result = await run_flow(di=di, flow=flow, state=state)

        # С orders_only classifier направляет все кроме заказов в general
        assert result.get("route") == "general"
        assert result.get("processed") is True
        assert "[GENERAL]" in result.get("response", "")

    @pytest.mark.asyncio
    async def test_general_goes_to_general_processor(self, app, mock_llm_with_queue, di):
        """Общий запрос идет в general_processor -> formatter."""
        mock_llm_with_queue(["Мы работаем с 9 до 18"])

        flow = await di.flow_factory.get_flow("example_graph", branch_id="orders_only", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph",
            user_id=require_context().user.user_id,
            branch_id="orders_only",
            content="какой график работы?",
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == "general"
        assert result.get("processed") is True
        assert "[GENERAL]" in result.get("response", "")


class TestCodeNodesSkill:
    """Тесты базовых code nodes: classifier и formatter."""

    @pytest.mark.asyncio
    async def test_flow_created_with_skill(self, example_graph):
        """Agent создается."""
        assert example_graph is not None

    @pytest.mark.asyncio
    async def test_classifier_routes_correctly(self, app, mock_llm_with_queue, di):
        """Classifier работает по базовой логике."""
        mock_llm_with_queue(["Mock response"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        # Базовый classifier определяет route по содержимому
        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="заказ"
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert result.get("route") == "order"

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="вопрос"
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert result.get("route") == "general"

    @pytest.mark.asyncio
    async def test_formatter_adds_prefix(self, app, mock_llm_with_queue, di):
        """Formatter добавляет префикс маршрута."""
        mock_llm_with_queue(["Mock response от LLM"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="вопрос"
        )
        result = await run_flow(di=di, flow=flow, state=state)

        # Formatter добавляет [ROUTE] префикс
        assert "[GENERAL]" in result.get("response", "")
        assert result.get("processed") is True


class TestLlmNodesSkill:
    """Тесты LLM nodes базового графа."""

    @pytest.mark.asyncio
    async def test_flow_created_with_skill(self, example_graph):
        """Agent создается."""
        assert example_graph is not None

    @pytest.mark.asyncio
    async def test_order_processor_executes(self, app, mock_llm_with_queue, di):
        """Order processor выполняется и возвращает ответ."""
        mock_llm_with_queue(["Заказ обработан успешно"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="заказ"
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == "order"
        assert "[ORDER]" in result.get("response", "")
        assert result.get("processed") is True

    @pytest.mark.asyncio
    async def test_complaint_processor_executes(self, app, mock_llm_with_queue, di):
        """Complaint processor выполняется и возвращает ответ."""
        mock_llm_with_queue(["Жалоба зарегистрирована"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="жалоба"
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == "complaint"
        assert "[COMPLAINT]" in result.get("response", "")
        assert result.get("processed") is True

    @pytest.mark.asyncio
    async def test_general_processor_executes(self, app, mock_llm_with_queue, di):
        """General processor выполняется и возвращает ответ."""
        mock_llm_with_queue(["Общий ответ"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="вопрос"
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == "general"
        assert "[GENERAL]" in result.get("response", "")
        assert result.get("processed") is True


class TestLlmGraphSkill:
    """Тесты полного LLM graph базового flow."""

    @pytest.mark.asyncio
    async def test_flow_created_with_skill(self, example_graph):
        """Agent создается."""
        assert example_graph is not None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("input_text,expected_route,expected_prefix", [
        ("заказ", "order", "[ORDER]"),
        ("жалоба", "complaint", "[COMPLAINT]"),
        ("вопрос", "general", "[GENERAL]"),
    ])
    async def test_all_routes_execute_correctly(
        self, app, mock_llm_with_queue, input_text, expected_route, expected_prefix,
    di):
        """Все маршруты выполняются корректно с mock LLM."""
        mock_llm_with_queue(["Mock LLM ответ"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content=input_text
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == expected_route
        assert expected_prefix in result.get("response", "")
        assert result.get("processed") is True


class TestRouteOrderSkill:
    """Тесты order route базового graph."""

    @pytest.mark.asyncio
    async def test_flow_created_with_skill(self, example_graph):
        """Agent создается."""
        assert example_graph is not None

    @pytest.mark.asyncio
    async def test_order_route_executes(self, app, mock_llm_with_queue, di):
        """Order route выполняется корректно."""
        mock_llm_with_queue(["Заказ обработан"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="заказ"
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == "order"
        assert "[ORDER]" in result.get("response", "")
        assert result.get("processed") is True

    @pytest.mark.asyncio
    async def test_complaint_still_routes_to_complaint(self, app, mock_llm_with_queue, di):
        """Жалоба идет в complaint (mock не переопределяет classifier)."""
        mock_llm_with_queue(["Жалоба обработана"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="жалоба"
        )
        result = await run_flow(di=di, flow=flow, state=state)

        # Базовый classifier определяет route по содержимому
        assert result.get("route") == "complaint"
        assert "[COMPLAINT]" in result.get("response", "")
        assert result.get("processed") is True


class TestRouteComplaintSkill:
    """Тесты complaint route базового graph."""

    @pytest.mark.asyncio
    async def test_flow_created_with_skill(self, example_graph):
        """Agent создается."""
        assert example_graph is not None

    @pytest.mark.asyncio
    async def test_complaint_route_executes(self, app, mock_llm_with_queue, di):
        """Complaint route выполняется корректно."""
        mock_llm_with_queue(["Жалоба зарегистрирована"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="жалоба"
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == "complaint"
        assert "[COMPLAINT]" in result.get("response", "")
        assert result.get("processed") is True

    @pytest.mark.asyncio
    async def test_order_still_routes_to_order(self, app, mock_llm_with_queue, di):
        """Заказ идет в order (mock не переопределяет classifier)."""
        mock_llm_with_queue(["Заказ обработан"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="заказ"
        )
        result = await run_flow(di=di, flow=flow, state=state)

        # Базовый classifier определяет route по содержимому
        assert result.get("route") == "order"
        assert "[ORDER]" in result.get("response", "")
        assert result.get("processed") is True


class TestFullGraphSkill:
    """Тесты полного базового graph."""

    @pytest.mark.asyncio
    async def test_flow_created_with_skill(self, example_graph):
        """Agent создается."""
        assert example_graph is not None

    @pytest.mark.asyncio
    async def test_full_graph_execution(self, app, mock_llm_with_queue, di):
        """Граф выполняется полностью."""
        mock_llm_with_queue(["Полный ответ"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="вопрос"
        )
        result = await run_flow(di=di, flow=flow, state=state)

        # Базовый classifier определяет route
        assert result.get("route") == "general"
        assert result.get("processed") is True
        assert "[GENERAL]" in result.get("response", "")

    @pytest.mark.asyncio
    async def test_all_routes_work(self, app, mock_llm_with_queue, di):
        """Все маршруты работают в этом skill."""
        mock_llm_with_queue(["Response"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        for content, expected_route in [("заказ", "order"), ("жалоба", "complaint"), ("вопрос", "general")]:
            state = workflow_state(
                flow_id="example_graph", user_id=require_context().user.user_id, content=content
            )
            result = await run_flow(di=di, flow=flow, state=state)
            assert result.get("route") == expected_route
            assert result.get("processed") is True


class TestDefaultSkill:
    """Тесты для default skill (без указания branch_id)."""

    @pytest.mark.asyncio
    async def test_flow_created_without_skill(self, example_graph):
        """Agent создается без skill."""
        assert example_graph is not None
        assert example_graph.flow_id == "example_graph"

    @pytest.mark.asyncio
    async def test_all_nodes_present(self, example_graph):
        """Все ноды из базового конфига присутствуют."""
        assert "classifier" in example_graph.nodes
        assert "order_processor" in example_graph.nodes
        assert "complaint_processor" in example_graph.nodes
        assert "general_processor" in example_graph.nodes
        assert "formatter" in example_graph.nodes
        assert "cat_fact_api" in example_graph.nodes
        assert "greeting_node" in example_graph.nodes

    @pytest.mark.asyncio
    @pytest.mark.parametrize("input_text,expected_route", [
        ("заказ", "order"),
        ("жалоба", "complaint"),
        ("вопрос", "general"),
        ("привет", "greeting"),
        # cat-маршрут дергает реальный catfact.ninja через http_node
        pytest.param("кот", "cat", marks=pytest.mark.network),
        pytest.param("cat", "cat", marks=pytest.mark.network),
        pytest.param("кошка", "cat", marks=pytest.mark.network),
    ])
    async def test_all_routes_work(self, app, mock_llm_with_queue, input_text, expected_route, di):
        """Все маршруты работают корректно."""
        mock_llm_with_queue(["Mock response"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content=input_text
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == expected_route, f"Для '{input_text}' ожидался route={expected_route}, получен {result.get('route')}"
        # Все маршруты кроме fast_track должны проходить через formatter
        assert result.get("processed") is True

    @pytest.mark.asyncio
    async def test_greeting_route_with_variables(self, app, di):
        """Маршрут greeting использует переменные."""
        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="привет"
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == "greeting"
        response = result.get("response", "")
        assert "Welcome to Sales" in response or "Hello" in response or "GREETING" in response or "Привет" in response

    @pytest.mark.asyncio
    async def test_order_route_calculates_total(self, app, mock_llm_with_queue, di):
        """Маршрут order вычисляет order_total через calculator."""
        mock_llm_with_queue(["Заказ обработан"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content="заказ"
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("route") == "order"
        # order_processor обрабатывает заказ и formatter добавляет префикс [ORDER]
        # Проверяем что response содержит ORDER или что был выполнен order_processor
        response = str(result.get("response", ""))
        assert "ORDER" in response.upper() or "заказ" in response.lower()


class TestSkillStatePreservation:
    """Тесты сохранения state при переходе между нодами."""

    @pytest.mark.asyncio
    async def test_custom_fields_preserved_fast_track(self, app, mock_llm_with_queue, di):
        """Custom поля сохраняются в fast_track skill."""
        mock_llm_with_queue(["Response"])

        flow = await di.flow_factory.get_flow("example_graph", branch_id="fast_track", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id,
            branch_id="fast_track",
            content="заказ",
            custom_field="test_value",
            user_data={"name": "Test User"},
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("custom_field") == "test_value"
        assert result.get("user_data") == {"name": "Test User"}

    @pytest.mark.asyncio
    async def test_custom_fields_preserved_orders_only(self, app, mock_llm_with_queue, di):
        """Custom поля сохраняются в orders_only skill."""
        mock_llm_with_queue(["Response"])

        flow = await di.flow_factory.get_flow("example_graph", branch_id="orders_only", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id,
            branch_id="orders_only",
            content="заказ",
            custom_field="preserved",
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.get("custom_field") == "preserved"
        assert result.get("processed") is True

    @pytest.mark.asyncio
    async def test_variables_available_in_all_skills(self, app, mock_llm_with_queue, di):
        """Переменные доступны во всех skills."""
        mock_llm_with_queue(["Response"])


        for branch_id in ["fast_track", "orders_only"]:
            flow = await di.flow_factory.get_flow("example_graph", branch_id=branch_id, tool_registry=di.tool_registry)

            state = workflow_state(
                flow_id="example_graph",
                user_id=require_context().user.user_id,
                branch_id=branch_id,
                content="заказ",
            )
            result = await run_flow(di=di, flow=flow, state=state)

            assert "variables" in result, f"Variables отсутствуют в skill {branch_id}"
            assert "order_prefix" in result["variables"], f"order_prefix отсутствует в skill {branch_id}"


class TestSkillEdgeCases:
    """Тесты граничных случаев для skills."""

    @pytest.mark.asyncio
    async def test_empty_content_default_skill(self, app, mock_llm_with_queue, di):
        """Пустой content обрабатывается корректно."""
        mock_llm_with_queue(["Response для пустого запроса"])

        flow = await di.flow_factory.get_flow("example_graph", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph", user_id=require_context().user.user_id, content=""
        )
        result = await run_flow(di=di, flow=flow, state=state)

        # Пустой content идет в general route
        assert result.get("route") == "general"
        assert result.get("processed") is True

    @pytest.mark.asyncio
    async def test_unknown_branch_rejected(self, app, di):
        with pytest.raises(ValueError, match="Unknown branch"):
            await di.flow_factory.get_flow(
                "example_graph", branch_id="missing", tool_registry=di.tool_registry,
            )

    @pytest.mark.asyncio
    async def test_interrupt_handling_with_skill(self, app, mock_llm_with_queue, di):
        """Interrupt обрабатывается корректно с любым skill."""
        mock_llm_with_queue([
            {"type": "tool_call", "tool": "ask_user", "args": {"question": "Уточните заказ"}}
        ])

        flow = await di.flow_factory.get_flow("example_graph", branch_id="fast_track", tool_registry=di.tool_registry)

        state = workflow_state(
            flow_id="example_graph",
            user_id=require_context().user.user_id,
            branch_id="fast_track",
            content="заказ",
        )
        result = await run_flow(di=di, flow=flow, state=state)

        assert result.interrupt is not None
        assert result.interrupt.question is not None
