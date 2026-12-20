"""Provision one test-only Firebase project. Never use the active gcloud project."""

import asyncio
import base64
import fcntl
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx2

from core.config.models import NativePushProvider
from core.push.channels import fcm_push_from_credentials
from core.push.fcm_credentials import resolve_fcm_credentials
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from mobile.scripts.firebase_profile import TEST_ROOT, packages, profile_env, require_test_project

API = "https://firebase.googleapis.com/v1beta1/"


def cloud(*args: str) -> str:
    cli = shutil.which("gcloud")
    if not cli:
        raise RuntimeError("Установите Google Cloud CLI и выполните gcloud auth login")
    result = subprocess.run([cli, *args, "--quiet"], capture_output=True, text=True, timeout=240)
    if result.returncode:
        # CLI output can contain personal account information or authentication URLs.
        raise RuntimeError(f"gcloud {' '.join(args[:2])} · проверьте вход и права в Google Cloud")
    return result.stdout.strip()


def request(client: httpx2.Client, path: str, data: JsonObject | None = None) -> JsonObject:
    response = client.get(API + path) if data is None else client.post(API + path, json=data)
    if response.status_code == 404 and data is None and path.count("/") == 1:
        return {}
    if not response.is_success:
        raise RuntimeError(f"Firebase {path} · HTTP {response.status_code}")
    return parse_json_object(response.content)


def create(client: httpx2.Client, path: str, data: JsonObject) -> None:
    operation = request(client, path, data)
    for _ in range(60):
        if operation.get("done"):
            if "error" in operation:
                raise RuntimeError(f"Firebase {path} · ошибка регистрации")
            return
        time.sleep(2)
        operation = request(client, str(operation["name"]))
    raise TimeoutError("Firebase registration")


def android_clients(stage: Path, project: str) -> None:
    token = cloud("auth", "print-access-token")
    path = f"projects/{project}"
    with httpx2.Client(headers={"Authorization": "Bearer " + token, "x-goog-user-project": project}, timeout=45) as client:
        if not request(client, path):
            create(client, path + ":addFirebase", {})
        apps = path + "/androidApps"
        registered = {str(require_json_object(item)["packageName"])
                      for item in require_json_array(request(client, apps).get("apps", []))}
        for package in packages():
            if package not in registered:
                create(client, apps, {"packageName": package})
        registered_apps = require_json_array(request(client, apps)["apps"])
        for item in registered_apps:
            app = require_json_object(item)
            package = str(app["packageName"])
            if package in packages():
                config = request(client, f"{apps}/{app['appId']}/config")
                directory = stage / package
                directory.mkdir(exist_ok=True)
                _ = (directory / "google-services.json").write_bytes(
                    base64.b64decode(str(config["configFileContents"]), validate=True)
                )
                print(f"Android · {package}")


def provision(stage: Path) -> None:
    if not cloud("auth", "list", "--filter=status:ACTIVE", "--format=value(account)"):
        raise RuntimeError("Сначала выполните gcloud auth login")
    marker = stage / "project"
    if not marker.exists():
        project = "linnex-push-test-" + uuid4().hex[:8]
        _ = marker.write_text(project)
    project = require_test_project(marker.read_text().strip())
    print("Firebase ·", project)
    flag = "--project=" + project
    if not cloud("projects", "list", f"--filter=projectId={project}", "--format=value(projectId)"):
        _ = cloud("projects", "create", project, "--name=Linnex Push Test", "--labels=environment=test")
    if cloud("projects", "describe", project, "--format=value(labels.environment)") != "test":
        raise RuntimeError("Только для тестового проекта")
    _ = cloud("services", "enable", "firebase.googleapis.com", "fcm.googleapis.com", "iam.googleapis.com", flag)
    android_clients(stage, project)
    account = f"linnex-push@{project}.iam.gserviceaccount.com"
    if not cloud("iam", "service-accounts", "list", f"--filter=email={account}", "--format=value(email)", flag):
        _ = cloud("iam", "service-accounts", "create", "linnex-push", flag)
    _ = cloud("projects", "add-iam-policy-binding", project, f"--member=serviceAccount:{account}",
              "--role=roles/firebasecloudmessaging.admin", "--condition=None")
    key = stage / "firebase.json"
    if not key.exists():
        _ = cloud("iam", "service-accounts", "keys", "create", str(key), f"--iam-account={account}", flag)


async def validate(root: Path) -> None:
    env = profile_env(root)
    provider = NativePushProvider(fcm_credentials_json=env["PUSH__FCM_CREDENTIALS_JSON"])
    sender = fcm_push_from_credentials(resolve_fcm_credentials(provider))
    if not sender:
        raise RuntimeError("FCM отключён")
    try:
        for attempt in range(13):
            try:
                await sender.check_authorization()
                print(env["PUSH__FCM_PROJECT_ID"], "· FCM validate_only OK")
                return
            except (PermissionError, ValueError):
                if attempt == 12:
                    raise
                await asyncio.sleep(5)
    finally:
        await sender.aclose()


def main() -> None:
    if os.environ.get("PUSH_TEST_FCM_FILE") or os.environ.get("PUSH_PROFILE"):
        raise RuntimeError("Запустите без PUSH_TEST_FCM_FILE и PUSH_PROFILE")
    _ = os.umask(0o077)
    TEST_ROOT.parent.mkdir(parents=True, exist_ok=True)
    with (TEST_ROOT.parent / ".setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if TEST_ROOT.exists():
            asyncio.run(validate(TEST_ROOT))
            return
        stage = TEST_ROOT.with_name(".test-setup")
        stage.mkdir(exist_ok=True)
        if stage.is_symlink() or stage.stat().st_mode & 0o077:
            raise RuntimeError("Нужен закрытый каталог настройки с правами 0700")
        provision(stage)
        asyncio.run(validate(stage))
        _ = stage.rename(TEST_ROOT)
        print("Профиль готов. Перезапустите тестовый стек командой make test-up.")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (OSError, KeyError, ValueError, httpx2.HTTPError, subprocess.SubprocessError) as exc:
        sys.exit(f"Настройка Firebase прервана ({type(exc).__name__}). Повторите make mobile-firebase-test.")
