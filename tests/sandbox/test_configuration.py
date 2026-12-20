"""Конфигурация и разделение ресурсов Sandbox."""


import pytest

from core.config.base import BaseSettings


def test_sandbox_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SANDBOX_EXEC__BUILD_TIMEOUT_SECONDS", "123")
    monkeypatch.setenv("SANDBOX_EXEC__BUILD_CONCURRENCY", "1")
    cfg = BaseSettings().sandbox_exec
    assert cfg.build_timeout_seconds == 123
    assert cfg.build_concurrency == 1
