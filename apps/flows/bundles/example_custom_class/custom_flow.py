"""
Пример кастомного класса react-ноды (flow).

Демонстрирует свой класс ноды с логикой до и после ReAct через super().ainvoke().
"""

from typing import ClassVar, override

from apps.flows.src.runtime.nodes import LlmNode, NodeInputs, NodeRunResult
from apps.flows.src.state import ExecutionState
from core.logging import get_logger
from core.types import JsonObject
from core.utils.time import format_instant, utcnow

logger = get_logger(__name__)


class CustomFlowWithLogging(LlmNode):
    """
    Нода с расширенным логированием.

    Добавляет:
    - Логирование времени начала/окончания
    - Подсчет итераций
    - Сохранение метаданных в state
    """

    name: ClassVar[str] = "custom_flow_with_logging"
    description: ClassVar[str | None] = "Нода с расширенным логированием и метриками"

    @override
    async def _run_impl(self, state: ExecutionState, inputs: NodeInputs) -> NodeRunResult:
        """Выполняет ноду с логированием до и после."""
        start_time = utcnow()
        logger.info("flows.custom_node.start", node_id=self.node_id, start_time=format_instant(start_time))

        metadata_raw = state.variables.get("__custom_metadata__")
        metadata: JsonObject = metadata_raw if isinstance(metadata_raw, dict) else {}
        state.variables["__custom_metadata__"] = metadata

        metadata["start_time"] = format_instant(start_time)
        metadata["llm_node_class"] = self.__class__.__name__

        result = await super()._run_impl(state, inputs)

        end_time = utcnow()
        duration = (end_time - start_time).total_seconds()

        logger.info("flows.custom_node.complete", node_id=self.node_id, end_time=format_instant(end_time), duration_seconds=duration)

        metadata["end_time"] = format_instant(end_time)
        metadata["duration_seconds"] = duration

        if isinstance(result, ExecutionState):
            return result
        return result if isinstance(result, dict) else {"result": result}


class CustomFlowWithPreprocessing(LlmNode):
    """
    Нода с предобработкой входных данных.

    Добавляет:
    - Нормализация текста
    - Контекст времени суток
    """

    name: ClassVar[str] = "custom_flow_with_preprocessing"
    description: ClassVar[str | None] = "Нода с предобработкой входных данных"

    @override
    async def _run_impl(self, state: ExecutionState, inputs: NodeInputs) -> NodeRunResult:
        """Выполняет ноду с предобработкой."""
        original_content = str(inputs.get("content", ""))
        processed_content = self._preprocess(original_content)

        logger.info("flows.custom_node.preprocess", node_id=self.node_id, original_preview=original_content[:50], processed_preview=processed_content[:50])

        inputs["content"] = processed_content
        state.variables["__original_content__"] = original_content

        result = await super()._run_impl(state, inputs)
        if isinstance(result, ExecutionState):
            return result
        return result if isinstance(result, dict) else {"result": result}

    def _preprocess(self, content: str) -> str:
        """Нормализация текста и контекст времени."""
        content = " ".join(content.split())
        current_hour = utcnow().hour
        if 6 <= current_hour < 12:
            time_context = "Сейчас утро."
        elif 12 <= current_hour < 18:
            time_context = "Сейчас день."
        elif 18 <= current_hour < 22:
            time_context = "Сейчас вечер."
        else:
            time_context = "Сейчас ночь."

        return f"{time_context} {content}"
