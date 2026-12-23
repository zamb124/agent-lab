"""Единый профиль исполнения Flow для Voice, входящих файлов и кода."""

from apps.flows.src.models.flow_config import FlowConfig
from core.models.context_models import Context
from core.models.flow_speech_settings import FLOW_SPEECH_KEY, FlowSpeechSettings
from core.types import model_json_object


def effective_flow_speech_settings(flow_config: FlowConfig, branch_id: str) -> FlowSpeechSettings:
    branch = flow_config.execution_branch(branch_id.strip() or "default")
    return (flow_config.speech or FlowSpeechSettings()).overlay(branch.speech if branch else None)


def attach_flow_speech_layers_to_context(ctx: Context, flow_config: FlowConfig, branch_id: str) -> None:
    settings = effective_flow_speech_settings(flow_config, branch_id)
    ctx.metadata = {**ctx.metadata, FLOW_SPEECH_KEY: model_json_object(settings, exclude_none=True)}
