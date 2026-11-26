"""Канал ответа триггера привязан к типу входа (TRIGGER_OUTPUT_CHANNELS)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from apps.flows.src.models import OutputAction, TriggerConfig, TriggerType
from apps.flows.src.models.enums import ChannelType
from apps.flows.src.models.trigger_config import TRIGGER_OUTPUT_CHANNELS


def _action(channel: ChannelType) -> OutputAction:
    return OutputAction(channel=channel, action="send_message", mapping={"text": "@state:response"})


def test_every_trigger_type_has_output_channel_rule() -> None:
    assert set(TRIGGER_OUTPUT_CHANNELS) == set(TriggerType)


@pytest.mark.parametrize(
    ("trigger_type", "channel"),
    [
        (TriggerType.TELEGRAM, ChannelType.EMAIL),
        (TriggerType.EMAIL, ChannelType.TELEGRAM),
        (TriggerType.WEBHOOK, ChannelType.SMS),
    ],
)
def test_channel_outside_trigger_type_is_rejected(trigger_type: TriggerType, channel: ChannelType) -> None:
    with pytest.raises(ValidationError, match="is not allowed for trigger type"):
        _ = TriggerConfig(trigger_id="t1", name="T", type=trigger_type, output_actions=[_action(channel)])


@pytest.mark.parametrize(
    ("trigger_type", "channel"),
    [
        (TriggerType.TELEGRAM, ChannelType.TELEGRAM),
        (TriggerType.EMAIL, ChannelType.EMAIL),
        (TriggerType.WEBHOOK, ChannelType.TELEGRAM),
        (TriggerType.WEBHOOK, ChannelType.WEBHOOK),
    ],
)
def test_channel_of_trigger_type_is_accepted(trigger_type: TriggerType, channel: ChannelType) -> None:
    trigger = TriggerConfig(trigger_id="t1", name="T", type=trigger_type, output_actions=[_action(channel)])
    assert ChannelType(trigger.output_actions[0].channel) == channel
