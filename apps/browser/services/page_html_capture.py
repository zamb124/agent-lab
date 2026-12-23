"""Захват значения со страницы после стабилизации навигации.

SPA продолжает клиентские переходы после ``goto``: ``page.content()`` и
``page.evaluate`` падают «page is navigating and changing the content».
Захват ждёт выбранную стадию навигации с ограниченным
числом повторов; постоянная навигация — ``PageNavigatingError`` (исход
нестабильного целевого сайта, а не дефект платформы).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal, Protocol

from playwright.async_api import Error as PlaywrightError

type LoadState = Literal["load", "domcontentloaded", "networkidle"]

# Playwright не типизирует эту гонку — единственный сигнал в тексте ошибки.
_NAVIGATING_MARKER = "navigating and changing the content"
_CAPTURE_ATTEMPTS = 3


class _Page(Protocol):
    async def wait_for_load_state(self, state: LoadState, /, *, timeout: float) -> None: ...


class PageNavigatingError(RuntimeError):
    """Страница не прекратила навигацию за отведённые попытки захвата."""


async def capture_settled_value[T](
    page: _Page,
    *,
    capture: Callable[[], Awaitable[T]],
    navigation_timeout_ms: int,
    state: LoadState = "load",
) -> T:
    """Дождаться load-state и выполнить ``capture``; navigating-гонка → retry.

    Ожидание load-state каждой попытки ограничено ``navigation_timeout_ms``;
    таймаут пробрасывается как ``PlaywrightTimeoutError``.
    """
    last_error: PlaywrightError | None = None
    for _ in range(_CAPTURE_ATTEMPTS):
        try:
            await page.wait_for_load_state(state, timeout=navigation_timeout_ms)
            return await capture()
        except PlaywrightError as exc:
            if _NAVIGATING_MARKER not in str(exc):
                raise
            last_error = exc
    raise PageNavigatingError(str(last_error))
