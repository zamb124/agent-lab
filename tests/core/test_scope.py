from __future__ import annotations

import pytest

from core.config import get_settings
from core.logging import bind_log_context, unbind_log_context
from core.logging.attributes import LOG_TEST_SCOPE
from core.test_scope import (
    MOCK_LLM_SIDE_EFFECT_NETWORKLE_SUMMARY,
    MOCK_LLM_SIDE_EFFECT_NOTE_MARKDOWN,
    live_test_model,
    mock_llm_side_effect_enqueue_labels,
    resolve_test_scope,
    side_effect_test_scope,
)


def test_side_effect_test_scope_appends_kind() -> None:
    assert (
        side_effect_test_scope("test_deadbeef", MOCK_LLM_SIDE_EFFECT_NETWORKLE_SUMMARY)
        == "test_deadbeef:networkle_summary"
    )
    assert (
        side_effect_test_scope("test_deadbeef", MOCK_LLM_SIDE_EFFECT_NOTE_MARKDOWN)
        == "test_deadbeef:note_markdown"
    )


def test_side_effect_test_scope_rejects_colon_in_kind() -> None:
    with pytest.raises(ValueError, match="must not contain"):
        _ = side_effect_test_scope("test_deadbeef", "networkle:summary")


def test_mock_llm_side_effect_enqueue_labels_none_without_scope() -> None:
    settings = get_settings()
    previous = settings.test_scope_default
    settings.test_scope_default = ""
    unbind_log_context(LOG_TEST_SCOPE)
    try:
        assert mock_llm_side_effect_enqueue_labels(MOCK_LLM_SIDE_EFFECT_NETWORKLE_SUMMARY) is None
    finally:
        settings.test_scope_default = previous


def test_resolve_test_scope_uses_settings_default_without_log_context() -> None:
    settings = get_settings()
    previous = settings.test_scope_default
    settings.test_scope_default = " test_e2e_static "
    unbind_log_context(LOG_TEST_SCOPE)
    try:
        assert resolve_test_scope() == "test_e2e_static"
    finally:
        settings.test_scope_default = previous


def test_mock_llm_side_effect_enqueue_labels_overrides_parent_scope() -> None:
    bind_log_context(**{LOG_TEST_SCOPE: "test_deadbeef"})
    try:
        assert mock_llm_side_effect_enqueue_labels(MOCK_LLM_SIDE_EFFECT_NETWORKLE_SUMMARY) == {
            LOG_TEST_SCOPE: "test_deadbeef:networkle_summary"
        }
    finally:
        unbind_log_context(LOG_TEST_SCOPE)


def test_live_model_requires_explicit_isolated_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    scope = "test_e2e_live" + "a" * 32
    monkeypatch.setattr(settings, "test_live_routes", {scope: "groq:openai/gpt-oss-120b"})
    try:
        bind_log_context(**{LOG_TEST_SCOPE: f"{scope}:memory"})
        assert live_test_model() is None
        bind_log_context(**{LOG_TEST_SCOPE: scope})
        assert live_test_model() == ("groq", "openai/gpt-oss-120b")
        monkeypatch.setattr(settings, "test_live_routes", {scope: "free"})
        assert live_test_model() == ("linnex_llm", "free")
        monkeypatch.setattr(settings, "test_live_routes", {scope: "groq:mock-test"})
        with pytest.raises(ValueError, match="provider:model"):
            _ = live_test_model()
        monkeypatch.setattr(settings, "test_live_routes", {"test_e2e_gw0": "free"})
        bind_log_context(**{LOG_TEST_SCOPE: "test_e2e_gw0"})
        with pytest.raises(ValueError, match="dedicated"):
            _ = live_test_model()
    finally:
        unbind_log_context(LOG_TEST_SCOPE)


def test_live_vision_rejects_another_provider_or_model(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.ai.providers import AICapability
    from core.ai.runtime import require_llm_model

    scope = "test_e2e_live" + "c" * 32
    monkeypatch.setattr(get_settings(), "test_live_routes", {scope: "google:vision-test"})
    try:
        bind_log_context(**{LOG_TEST_SCOPE: scope + ":summary"})
        assert require_llm_model(AICapability.LLM_VISION, model="google:vision-test").provider == "mock"
        bind_log_context(**{LOG_TEST_SCOPE: scope})
        for model in ("google:other", "openrouter:vision-test", None):
            with pytest.raises(ValueError, match="isolated test route"):
                _ = require_llm_model(AICapability.LLM_VISION, model=model)
    finally:
        unbind_log_context(LOG_TEST_SCOPE)


def test_live_auto_uses_only_dynamic_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.clients.llm.client import LLMClient
    from tests.fixtures.llm_runtime import make_test_llm_client_factory

    settings = get_settings()
    scope = "test_e2e_live" + "b" * 32
    monkeypatch.setattr(settings, "test_live_routes", {scope: "free"})
    monkeypatch.setattr(settings.llm.openrouter, "api_key", "test-only")
    pool = settings.llm.platform_free_pool
    monkeypatch.setattr(pool, "enabled", True)
    bind_log_context(**{LOG_TEST_SCOPE: scope})
    try:
        factory = make_test_llm_client_factory()
        client = factory.create()
        assert isinstance(client, LLMClient)
        assert client.platform_default_free_pool and client.candidate_resolver is not None
        assert client.static_candidates == ()
        monkeypatch.setattr(pool, "enabled", False)
        with pytest.raises(RuntimeError, match="configured platform free pool"):
            _ = factory.create()
    finally:
        unbind_log_context(LOG_TEST_SCOPE)
