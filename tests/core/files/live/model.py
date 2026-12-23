"""Explicit real provider for file acceptance."""

from scripts.testing.profiles import file_vision_route
from tests.core.clients.live_llm_provider_helpers import configured_provider


def live_file_model() -> str:
    route = file_vision_route()
    _ = configured_provider(route.partition(":")[0])
    return route
