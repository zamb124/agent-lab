"""Исполнение A2A и обработчики исходящих сообщений."""

from .base import BaseChannel, BaseChannelHandler, PermissionDenied
from .email import EmailChannelHandler
from .registry import ChannelRegistry, create_default_channel_registry
from .sms import SmsChannelHandler
from .telegram import TelegramChannelHandler
from .webhook import WebhookChannelHandler

__all__ = [
    # Каналы коммуникации
    "BaseChannel",
    "PermissionDenied",
    # Handlers для отправки
    "BaseChannelHandler",
    "ChannelRegistry",
    "TelegramChannelHandler",
    "WebhookChannelHandler",
    "EmailChannelHandler",
    "SmsChannelHandler",
    "create_default_channel_registry",
]
