"""
Контракт поведения триггеров по TriggerType: пост-выход flow, UI, эффективные output_actions.
"""


from apps.flows.src.models import TriggerConfig
from apps.flows.src.models.channel_config import OutputAction, default_output_actions_for_trigger
from apps.flows.src.models.enums import TriggerType


def trigger_supports_post_flow_output(trigger_type: TriggerType) -> bool:
    return trigger_type not in (TriggerType.CRON, TriggerType.PLATFORM_EVENT)


def effective_output_actions_for_trigger(trigger: TriggerConfig) -> list[OutputAction]:
    if not trigger_supports_post_flow_output(trigger.type):
        return []
    if not trigger.post_flow_output_enabled:
        return []
    if trigger.output_actions:
        return list(trigger.output_actions)
    return default_output_actions_for_trigger(trigger.trigger_id, trigger.type)


__all__ = [
    "effective_output_actions_for_trigger",
    "trigger_supports_post_flow_output",
]
