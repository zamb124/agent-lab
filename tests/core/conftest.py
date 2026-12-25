"""Model checks use synthetic catalogs and private MockLLM instances."""

import pytest

from core.ai.llm_models_service import LLMModelsService
from tests.core.clients.live_llm_provider_helpers import MockProviderChat
from tests.fixtures.router_gateway import control as control
from tests.fixtures.router_gateway import router_executable as router_executable


@pytest.fixture
def provider_chat(local_providers: LLMModelsService) -> MockProviderChat:
    return MockProviderChat(local_providers)
