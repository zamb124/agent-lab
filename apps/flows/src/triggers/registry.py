"""
TriggerRegistry - управление регистрацией триггеров.

Ключевой компонент:
- sync_triggers() вызывается при сохранении агента
- Находит diff между предыдущими и текущими триггерами
- Вызывает register/unregister для handlers
"""


from apps.flows.src.models import FlowConfig, TriggerConfig, TriggerStatus, TriggerType
from apps.flows.src.triggers.handlers.base import BaseTriggerHandler
from core.logging import get_logger

logger = get_logger(__name__)


def _trigger_type_str(trigger_type: TriggerType) -> str:
    return trigger_type.value


class TriggerReregisterUnsupportedError(Exception):
    """Нет handler для типа триггера — внешняя перерегистрация не применима."""

    def __init__(self, trigger_type: TriggerType) -> None:
        self.trigger_type: TriggerType = trigger_type
        super().__init__(
            f"No trigger handler for type {_trigger_type_str(trigger_type)}; reregister not supported"
        )


class TriggerReregisterDisabledError(Exception):
    """Триггер выключен — перерегистрация снаружи не выполняется."""

    def __init__(self) -> None:
        super().__init__("Trigger is disabled; enable it before reregistering hooks")


class TriggerRegistry:
    """
    Реестр и менеджер триггеров.

    Отвечает за:
    - Регистрацию handlers для разных типов триггеров
    - Синхронизацию триггеров при сохранении агента
    - Получение handler по типу триггера
    """

    def __init__(self, base_url: str):
        """
        Аргументы:
            base_url: Базовый URL сервиса для webhook URLs
        """
        self.base_url: str = base_url
        self._handlers: dict[TriggerType, BaseTriggerHandler] = {}

    def register_handler(
        self,
        trigger_type: TriggerType,
        handler: BaseTriggerHandler,
    ) -> None:
        """
        Регистрирует handler для типа триггера.

        Аргументы:
            trigger_type: Тип триггера
            handler: Готовый handler
        """
        self._handlers[trigger_type] = handler
        logger.info("flows.trigger.registered", trigger_type=trigger_type.value)

    def get_handler(self, trigger_type: TriggerType) -> BaseTriggerHandler | None:
        """
        Получает handler по типу триггера.

        Аргументы:
            trigger_type: Тип триггера

        Возвращает:
            Handler или None
        """
        return self._handlers.get(trigger_type)

    async def sync_triggers(
        self,
        flow_id: str,
        previous_config: FlowConfig | None,
        current_config: FlowConfig,
    ) -> FlowConfig:
        """
        Синхронизирует триггеры при сохранении агента.

        Находит diff между предыдущими и текущими триггерами и вызывает
        register/unregister для каждого изменения.

        Аргументы:
            flow_id: ID агента
            previous_config: Сохранённый до этого конфиг (None для нового агента)
            current_config: Сохраняемый конфиг

        Возвращает:
            Обновлённый current_config с runtime данными триггеров
        """
        previous_triggers = previous_config.triggers if previous_config else {}
        current_triggers = current_config.triggers

        previous_ids = set(previous_triggers.keys())
        current_ids = set(current_triggers.keys())

        # Триггеры для удаления
        removed_ids = previous_ids - current_ids

        # Триггеры для добавления
        added_ids = current_ids - previous_ids

        # Триггеры которые могли измениться
        common_ids = previous_ids & current_ids

        # Снятие с регистрации удалённых
        for trigger_id in removed_ids:
            trigger = previous_triggers[trigger_id]
            await self._unregister_trigger(flow_id, trigger)

        # Регистрация новых
        for trigger_id in added_ids:
            trigger = current_triggers[trigger_id]
            if trigger.enabled:
                updated_trigger = await self._register_trigger(flow_id, trigger)
                current_triggers[trigger_id] = updated_trigger

        # Проверяем изменения в существующих
        for trigger_id in common_ids:
            previous_trigger = previous_triggers[trigger_id]
            current_trigger = current_triggers[trigger_id]

            if self._trigger_changed(previous_trigger, current_trigger):
                # Перерегистрируем
                await self._unregister_trigger(flow_id, previous_trigger)
                if current_trigger.enabled:
                    current_trigger.schedule_id = None
                    updated_trigger = await self._register_trigger(flow_id, current_trigger)
                    current_triggers[trigger_id] = updated_trigger
                else:
                    # Отключён — обновляем статус
                    current_trigger.status = TriggerStatus.INACTIVE
                    current_triggers[trigger_id] = current_trigger

        # Обновляем конфиг
        current_config.triggers = current_triggers
        return current_config

    async def register_all(self, flow_id: str, config: FlowConfig) -> FlowConfig:
        """
        Регистрирует все enabled триггеры агента.

        Используется при старте сервиса для восстановления триггеров.

        Аргументы:
            flow_id: ID агента
            config: Конфигурация агента

        Возвращает:
            Обновленный конфиг
        """
        for trigger_id, trigger in config.triggers.items():
            if trigger.enabled:
                updated_trigger = await self._register_trigger(flow_id, trigger)
                config.triggers[trigger_id] = updated_trigger

        return config

    async def unregister_all(self, flow_id: str, config: FlowConfig) -> None:
        """
        Снимает все триггеры агента.

        Используется при удалении агента.

        Аргументы:
            flow_id: ID агента
            config: Конфигурация агента
        """
        for trigger in config.triggers.values():
            if trigger.status == TriggerStatus.ACTIVE:
                await self._unregister_trigger(flow_id, trigger)

    async def reregister_trigger(
        self,
        flow_id: str,
        trigger: TriggerConfig,
    ) -> TriggerConfig:
        """
        Снимает триггер с внешней стороны и регистрирует заново (например Telegram setWebhook).

        Требует зарегистрированный handler и trigger.enabled.
        """
        if not trigger.enabled:
            raise TriggerReregisterDisabledError()
        handler = self.get_handler(trigger.type)
        if handler is None:
            raise TriggerReregisterUnsupportedError(trigger.type)
        await self._unregister_trigger(flow_id, trigger)
        return await self._register_trigger(flow_id, trigger)

    async def _register_trigger(
        self,
        flow_id: str,
        trigger: TriggerConfig,
    ) -> TriggerConfig:
        """
        Регистрирует один триггер.

        Аргументы:
            flow_id: ID агента
            trigger: Конфигурация триггера

        Возвращает:
            Обновленный trigger с runtime данными
        """
        handler = self.get_handler(trigger.type)

        trigger_type_str = trigger.type.value

        if handler is None:
            logger.warning(
                "trigger.handler_missing",
                trigger_type=trigger_type_str,
                flow_id=flow_id,
                trigger_id=trigger.trigger_id,
            )
            trigger.status = TriggerStatus.ERROR
            trigger.last_error = f"No handler for type {trigger_type_str}"
            return trigger

        try:
            updated_trigger = await handler.register(flow_id, trigger)
            logger.info(
                "trigger.registered",
                flow_id=flow_id,
                trigger_id=trigger.trigger_id,
                trigger_type=trigger_type_str,
            )
            return updated_trigger
        except Exception as e:
            logger.error(
                "trigger.register_failed",
                flow_id=flow_id,
                trigger_id=trigger.trigger_id,
                error=str(e),
            )
            trigger.status = TriggerStatus.ERROR
            trigger.last_error = str(e)
            return trigger

    async def _unregister_trigger(
        self,
        flow_id: str,
        trigger: TriggerConfig,
    ) -> None:
        """
        Снимает один триггер.

        Аргументы:
            flow_id: ID агента
            trigger: Конфигурация триггера
        """
        handler = self.get_handler(trigger.type)
        trigger_type_str = trigger.type.value

        if handler is None:
            logger.warning(
                "trigger.unregister_handler_missing",
                trigger_type=trigger_type_str,
                flow_id=flow_id,
                trigger_id=trigger.trigger_id,
            )
            return

        try:
            await handler.unregister(flow_id, trigger)
            logger.info(
                "trigger.unregistered",
                flow_id=flow_id,
                trigger_id=trigger.trigger_id,
                trigger_type=trigger_type_str,
            )
        except Exception as e:
            logger.error(
                "trigger.unregister_failed",
                flow_id=flow_id,
                trigger_id=trigger.trigger_id,
                error=str(e),
            )

    def _trigger_changed(
        self,
        previous_trigger: TriggerConfig,
        current_trigger: TriggerConfig,
    ) -> bool:
        """
        Проверяет изменился ли триггер.

        Сравнивает ключевые поля, игнорируя runtime данные.
        """
        if previous_trigger.enabled != current_trigger.enabled:
            return True

        if previous_trigger.type != current_trigger.type:
            return True

        if previous_trigger.config != current_trigger.config:
            return True

        return False


__all__ = [
    "TriggerRegistry",
    "TriggerReregisterUnsupportedError",
    "TriggerReregisterDisabledError",
]
