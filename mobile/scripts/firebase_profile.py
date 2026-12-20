"""Single source for the local Android test build, preflight and test stack."""

import base64
import os
import re
from pathlib import Path

from core.config import BaseSettings, get_settings
from core.push.products import product_catalog
from core.types import parse_json_object, require_json_array, require_json_object

TEST_ROOT = Path.home() / ".config/linnex/push/test"
RELEASE_CLIENTS = Path.home() / ".android-keys"


def packages() -> list[str]:
    return [app.android for app in product_catalog().products.values() if app.push.provider == "default"]


def require_test_project(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"linnex-push-test-[0-9a-f]{8}", value):
        raise ValueError("Expected a dedicated Linnex test project")
    return value


def firebase_status(package: str, project: str | None, from_env: bool, root: Path = RELEASE_CLIENTS) -> str:
    path = root / package / "google-services.json"
    encoded = os.environ.get("ANDROID_GOOGLE_SERVICES_JSON_BASE64") if from_env else None
    if not encoded and not path.is_file():
        return "нет google-services.json"
    raw = base64.b64decode(encoded, validate=True) if encoded else path.read_bytes()
    config = parse_json_object(raw, "google-services.json")
    info = require_json_object(config["project_info"])
    if not project:
        return "нет серверного ключа"
    if info["project_id"] != project:
        return "разные проекты Firebase на сервере и устройстве"
    for entry in require_json_array(config["client"]):
        client = require_json_object(require_json_object(entry)["client_info"])
        android = client.get("android_client_info")
        if isinstance(android, dict) and android.get("package_name") == package:
            if not str(client.get("mobilesdk_app_id")).startswith(f"1:{info['project_number']}:android:"):
                return "неверный идентификатор Android"
            return "OK"
    return "нет пакета в Firebase"


def private_key_file(path: Path) -> str:
    if not path.is_absolute() or path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("Expected a private service account file")
    return path.read_text()


def profile_env(root: Path) -> dict[str, str]:
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise ValueError("Expected a private profile directory")
    raw = private_key_file(root / "firebase.json")
    key = parse_json_object(raw, "firebase.json")
    project = require_test_project(key["project_id"])
    if (root / "project").read_text().strip() != project:
        raise ValueError("Unexpected Firebase project")
    if (key["type"] != "service_account" or key["client_email"] != f"linnex-push@{project}.iam.gserviceaccount.com"
            or key["token_uri"] != "https://oauth2.googleapis.com/token"):
        raise ValueError("Unexpected test sender")
    for package in packages():
        status = firebase_status(package, project, False, root)
        if status != "OK":
            raise ValueError(f"{package} · {status}")
    return {"PUSH__FCM_PROJECT_ID": project, "PUSH__FCM_CREDENTIALS_JSON": raw}


def stack_fcm_env() -> dict[str, str]:
    # The stack never reads the isolated sender, release profile or staging area.
    return profile_env(TEST_ROOT) if TEST_ROOT.exists() else {}


def android_settings() -> tuple[BaseSettings, Path]:
    settings = get_settings().model_copy(deep=True)
    if not settings.push.apns_use_sandbox:
        raise ValueError("Expected test settings")
    isolated = os.environ.get("PUSH_TEST_FCM_FILE")
    if isolated and not os.environ.get("PUSH_PROFILE"):
        settings.push.fcm_credentials_json = private_key_file(Path(isolated).expanduser())
        settings.push.fcm_project_id = None
        return settings, RELEASE_CLIENTS
    if isolated or os.environ.get("PUSH_PROFILE", "test") != "test":
        raise ValueError("Conflicting test profile")
    env = profile_env(TEST_ROOT)
    settings.push.fcm_credentials_json = env["PUSH__FCM_CREDENTIALS_JSON"]
    settings.push.fcm_project_id = env["PUSH__FCM_PROJECT_ID"]
    return settings, TEST_ROOT
