"""По умолчанию офлайн. PUSH_CHECK_OAUTH=1 проверяет FCM без отправки уведомлений."""

import asyncio
import os
import sys
from pathlib import Path

import httpx2

from core.config import get_settings
from core.push.channels import build_push_channels
from core.push.products import product_catalog
from mobile.scripts.firebase_profile import (
    RELEASE_CLIENTS,
    TEST_ROOT,
    android_settings,
    firebase_status,
)


async def main() -> int:
    clients = RELEASE_CLIENTS
    profile_name = os.environ.get("PUSH_PROFILE")
    if profile_name not in (None, "test", "production"):
        raise ValueError("Unknown push profile")
    if os.environ.get("PUSH_TEST_FCM_FILE") or profile_name == "test" or (not profile_name and TEST_ROOT.exists()):
        settings, clients = android_settings()
        print("FCM ·", "тестовый профиль" if clients == TEST_ROOT else "изолированная проверка")
    else:
        settings = get_settings().model_copy(deep=True)
    if os.environ.get("PUSH_PROFILE") == "production":
        root = Path.home() / ".config/linnex/push/production"
        key, = root.glob("AuthKey_*.p8")
        settings.push.apns_key_id = key.stem.removeprefix("AuthKey_")
        settings.push.apns_team_id = os.environ.get("PUSH_APNS_TEAM_ID", "MLL2V8KTV4")
        settings.push.apns_private_key = key.read_text()
        settings.push.apns_use_sandbox = False
        settings.push.fcm_credentials_json = (root / "firebase.json").read_text()
        settings.push.fcm_project_id = None
    channels = build_push_channels(settings)
    products = product_catalog().products
    requested = os.environ.get("PRODUCT")
    if requested and requested not in products:
        raise ValueError("Unknown PRODUCT")
    print("Web/PWA", "VAPID настроен" if channels.web_push else "нет VAPID")
    ready = channels.web_push is not None
    checked: set[str] = set()
    for name, app in products.items():
        if requested and name != requested:
            continue
        provider = app.push.provider
        profile = settings.push if provider == "default" else settings.push.native_providers[provider]
        active = channels.providers[provider]
        apns = "sandbox" if profile.apns_use_sandbox else "production"
        if active.apns_push is None:
            apns = "нет ключа"
        project = active.fcm_push.project_id if active.fcm_push else None
        android = firebase_status(app.android, project, bool(requested) and clients == RELEASE_CLIENTS, clients)
        print(name, "·", provider, "·", ", ".join(app.push.routes), "· APNs", apns, "· Android", android)
        ready &= active.apns_push is not None and android == "OK" and active.fcm_push is not None
        if os.environ.get("PUSH_CHECK_OAUTH") == "1" and active.fcm_push and provider not in checked and android == "OK":
            checked.add(provider)
            try:
                await active.fcm_push.check_authorization()
            except PermissionError as exc:
                print(provider, "· FCM ·", exc)
                ready = False
            except httpx2.HTTPError as exc:
                # Do not log request URLs, headers, token responses or credentials.
                try:
                    host = exc.request.url.host
                except RuntimeError:
                    host = ""
                phase = {"oauth2.googleapis.com": "OAuth", "fcm.googleapis.com": "validate_only"}.get(host, "Google")
                print(provider, "· FCM · ошибка соединения ·", phase, "·", type(exc).__name__)
                ready = False
            except ValueError:
                print(provider, "· FCM · не удалось получить токен Google, проверьте сервисный аккаунт")
                ready = False
            else:
                print(provider, "· FCM · Google подтвердил права отправителя (validate_only)")
            finally:
                await active.fcm_push.aclose()
    print("Для подтверждения получения на устройстве нужен тестовый push.")
    return 0 if ready else 1


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Проверьте конфигурацию push и PRODUCT ({type(exc).__name__})")
