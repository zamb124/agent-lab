"""По умолчанию офлайн. PUSH_CHECK_OAUTH=1 проверяет FCM без отправки уведомлений."""

import asyncio
import base64
import os
import sys
from pathlib import Path

import httpx2

from core.config import get_settings
from core.push.channels import build_push_channels
from core.push.fcm_credentials import resolve_fcm_credentials
from core.push.products import product_catalog
from core.types import parse_json_object, require_json_array, require_json_object


def firebase_status(package: str, project: str | None, from_env: bool) -> str:
    path = Path.home() / ".android-keys" / package / "google-services.json"
    encoded = os.environ.get("ANDROID_GOOGLE_SERVICES_JSON_BASE64") if from_env else None
    if not encoded and not path.is_file():
        return "нет google-services.json"
    raw = base64.b64decode(encoded) if encoded else path.read_bytes()
    config = parse_json_object(raw, "google-services.json")
    packages: set[str] = set()
    for entry in require_json_array(config["client"]):
        client = require_json_object(require_json_object(entry)["client_info"])
        android = client.get("android_client_info")
        if isinstance(android, dict) and isinstance(name := android.get("package_name"), str):
            packages.add(name)
    if package not in packages:
        return "нет пакета в Firebase"
    if not project:
        return "нет серверного ключа"
    if require_json_object(config["project_info"])["project_id"] != project:
        return "разные проекты Firebase на сервере и устройстве"
    return "OK"


async def main() -> int:
    settings = get_settings()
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
        credentials = resolve_fcm_credentials(profile)
        project = credentials.project_id if credentials else None
        android = firebase_status(app.android, project, bool(requested))
        print(name, "·", provider, "·", ", ".join(app.push.routes), "· APNs", apns, "· Android", android)
        ready &= active.apns_push is not None and android == "OK"
        if os.environ.get("PUSH_CHECK_OAUTH") == "1" and active.fcm_push and provider not in checked:
            checked.add(provider)
            try:
                await active.fcm_push.check_authorization()
            except httpx2.HTTPError:
                print(provider, "· FCM · ошибка соединения с Google")
                ready = False
            except ValueError:
                print(provider, "· FCM · не удалось получить токен Google, проверьте сервисный аккаунт")
                ready = False
            else:
                print(provider, "· FCM · получен токен Google")
            finally:
                await active.fcm_push.aclose()
    print("Проверены локальные параметры. Права провайдеров и получение на устройстве требуют тестового push.")
    return 0 if ready else 1


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Проверьте конфигурацию push и PRODUCT ({type(exc).__name__})")
