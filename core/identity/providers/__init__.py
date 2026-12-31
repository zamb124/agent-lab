"""
OAuth провайдеры авторизации.
"""

from core.identity.providers.apple import AppleProvider
from core.identity.providers.github import GithubProvider
from core.identity.providers.google import GoogleProvider
from core.identity.providers.sber import SberProvider
from core.identity.providers.vk import VkProvider
from core.identity.providers.yandex import YandexProvider

__all__ = [
    "YandexProvider",
    "VkProvider",
    "SberProvider",
    "GoogleProvider",
    "GithubProvider",
    "AppleProvider",
]













