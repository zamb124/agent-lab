"""Auth route config для /desktop-auth — публичная входная точка device login."""

from __future__ import annotations

from core.middleware.auth.route_config import RouteMatcher


def test_desktop_auth_page_is_anonymous_entrypoint() -> None:
    """Страница /desktop-auth отдаётся без сессии: первый вход пользователя IDE
    начинается с анонимной загрузки SPA, авторизация — через auth modal с returnPath.
    Approve API при этом остаётся защищённым."""
    matcher = RouteMatcher()

    rule = matcher.match("/desktop-auth")
    assert rule is not None
    assert rule.auth_required is False
    assert rule.context_type == "anonymous"

    approve = matcher.match("/api/desktop-auth/approve")
    assert approve is not None
    assert approve.auth_required is True
