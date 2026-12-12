"""Сессия устройства: протухший api_key выталкивает окно в повторный вход, вход восстанавливает чат."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from playwright.async_api import expect

from core.models.api_key import ApiKeyRecord
from tests.ui.desktop.harness import DesktopBridge, open_signed_in_chat


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_expired_session_expels_to_relogin(
    desktop: DesktopBridge, unique_id: str, tmp_path: Path
) -> None:
    """Ключ отозван на сервере → фоновый подхват получает 401 → окно уходит в повторный вход.

    Путь production один-в-один: ядро видит unauthorized на dispatch, эмитит
    `desktop://session-expired`, shell показывает вход с объяснением. Повторный вход
    выпускает новый ключ — чат возвращается, контекст переживает в localStorage.
    """
    shell, chat, composer = await open_signed_in_chat(desktop)

    # Ключ устройства отозван — как делают конкуренты при logout-invalidate, и как
    # случится в проде при отзыве доступа или ротации. Секрет известен только устройству,
    # в БД лежит sha256 — инвалидация по хэшу, а не по пользователю (чужие ключи не страдают).
    credentials = json.loads((tmp_path / "credentials.json").read_text())
    key_hash = hashlib.sha256(str(credentials["account"]["api_key"]).encode()).hexdigest()
    _ = await ApiKeyRecord.objects.filter(key_hash=key_hash).update(revoked=True)

    # Проактивный канал: pump повторяет dispatch каждые 250 мс, 401 неизбежен за секунды.
    notice = shell.locator('[data-canon="session-expired"]')
    await expect(notice).to_be_visible(timeout=15_000)
    # Чат ушёл — единственный осмысленный экран для мёртвой сессии: вход.
    await expect(chat).not_to_be_visible(timeout=5_000)

    # Повторный вход: браузерный approval выдаёт устройству новый ключ, чат возвращается.
    await shell.locator("button.cta").click()
    await expect(chat).to_be_visible(timeout=60_000)
    await expect(composer).to_be_visible(timeout=45_000)
    # Флаг протухания сброшен успешным входом — объяснение больше не показывается.
    await expect(notice).not_to_be_visible()
