"""Merge explicitly supplied deployment credentials with the live Helm Secret."""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TypedDict, cast

ROOT = Path(__file__).resolve().parents[2]


class Binding(TypedDict):
    key: str
    env: str


BINDINGS = cast(dict[str, Binding], json.loads(
    (ROOT / "deploy/helm/agent-lab/files/platform-secrets.json").read_bytes()
))
INPUTS = {item["env"]: field for field, item in BINDINGS.items() if item["env"]}
# Existing repository names and file-based operator inputs. Never choose between conflicting values.
ALIASES = {
    name.replace("__", "_"): name for name in INPUTS
    if name.startswith(("PUSH__", "STT__", "TTS__", "PROXY__"))
    or name in {"LLM__OPENROUTER__API_KEY", "LLM__BOTHUB__API_KEY"}
}
# Rotating these also requires a coordinated data, database or trust migration.
PROTECTED = {
    "postgresPassword", "authJwtSecret", "secretsEncryptionKey", "executionTokenPrivateKey",
    "openfgaApiToken", "routerControlToken", "routerInferenceToken", "s3AccessKey", "s3SecretKey",
}


def live_secret(namespace: str) -> dict[str, str] | None:
    result = subprocess.run(
        ["kubectl", "get", "secret", "platform-secrets", "-n", namespace, "--ignore-not-found", "-o", "json"],
        capture_output=True, check=False,
    )
    if result.returncode:
        sys.exit("Не удалось прочитать platform-secrets. Проверьте кластер и права доступа.")
    if not result.stdout.strip():
        return None
    data = cast(dict[str, dict[str, str]], json.loads(result.stdout)).get("data", {})
    current = {key: base64.b64decode(value, validate=True).decode() for key, value in data.items()}
    if not current.get("postgres-password") or not current.get("auth-jwt-secret"):
        sys.exit("В platform-secrets отсутствуют обязательные поля postgres-password или auth-jwt-secret.")
    return current


def validate_key(value: object, name: str) -> str:
    if not isinstance(value, str) or not value or value.startswith("YOUR_") or not all("!" <= ch <= "~" for ch in value):
        sys.exit(f"Проверьте значение {name}")
    return value


def _json(value: str, name: str) -> object:
    try:
        return cast(object, json.loads(value))
    except ValueError:
        sys.exit(f"Некорректный JSON в {name}")


def _array(value: str, name: str) -> list[str]:
    array = _json(value, name)
    if not isinstance(array, list) or not array:
        sys.exit(f"{name} должен содержать непустой массив")
    for item in cast(list[object], array):
        _ = validate_key(item, name)
    return cast(list[str], array)


def _execution_keys(data: dict[str, str]) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    raw = data["executionTokenPrivateKey"]
    try:
        seed = (base64.b64decode(raw + "=" * (-len(raw) % 4), altchars=b"-_", validate=True) if raw else
                hmac.new(data["authJwtSecret"].encode(), b"platform.capability.execution_token.ed25519.v1",
                         hashlib.sha256).digest())
        public = Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    except ValueError:
        sys.exit("Некорректный EXECUTION_TOKEN_PRIVATE_KEY")
    data["executionTokenPrivateKey"] = base64.urlsafe_b64encode(seed).decode().rstrip("=")
    data["executionTokenPublicKey"] = base64.urlsafe_b64encode(public).decode().rstrip("=")


def file_inputs(env: dict[str, str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for name in ("APNS_PRIVATE_KEY", "FCM_CREDENTIALS", "NATIVE_PROVIDERS"):
        if path := env.get(f"PUSH_{name}_FILE"):
            variable = "PUSH__" + name + ("_JSON" if name == "FCM_CREDENTIALS" else "")
            if env.get(variable) or env.get(variable.replace("__", "_")):
                sys.exit(f"Выберите один источник {variable}")
            result[variable] = Path(path).read_text()
    return result


def merge(current: dict[str, str] | None, env: dict[str, str]) -> dict[str, str]:
    data = {field: (current or {}).get(item["key"], "") for field, item in BINDINGS.items()}
    supplied: set[str] = set()
    for name, value in env.items():
        field = INPUTS.get(ALIASES.get(name, name))
        if not field or value == "":
            continue
        if not value.strip() or "\0" in value or value.strip().startswith("YOUR_"):
            sys.exit(f"Проверьте значение {name}")
        if field in supplied and value != data[field]:
            sys.exit(f"Конфликт имён для {BINDINGS[field]['env']}")
        if field in PROTECTED and data[field] and data[field] != value:
            sys.exit(f"{name} требует отдельной согласованной ротации")
        if field.startswith("llm") and field.endswith("ApiKeys"):
            _ = _array(value, name)
        elif field.endswith("ApiKey"):
            _ = validate_key(value, name)
        data[field] = value
        supplied.add(field)
    if not data["postgresPassword"] or not data["authJwtSecret"]:
        sys.exit("Для первой установки нужны POSTGRES_PASSWORD и AUTH_JWT_SECRET")
    if not data["executionTokenPrivateKey"] and data["executionTokenPublicKey"]:
        sys.exit("Нужен закрытый ключ для существующего EXECUTION_TOKEN_PUBLIC_KEY")
    if not data["executionTokenPublicKey"] or "executionTokenPrivateKey" in supplied:
        public = data["executionTokenPublicKey"]
        _execution_keys(data)
        if public and public != data["executionTokenPublicKey"]:
            sys.exit("EXECUTION_TOKEN_PRIVATE_KEY не соответствует открытому ключу")
    if vk := data["authVkClientId"]:
        if not vk.isascii() or not vk.isdecimal():
            sys.exit("AUTH_VK_CLIENT_ID должен содержать только цифры")
    sber = {field for field in data if field.startswith("authSber")}
    if supplied & sber and not sber <= supplied:
        sys.exit("Передайте весь комплект AUTH_SBER_*")
    data["proxyEnabled"] = data["proxyEnabled"] or "false"
    if data["proxyEnabled"].lower() not in ("true", "false"):
        sys.exit("PROXY__ENABLED должен быть true или false")
    data["proxyProxies"] = data["proxyProxies"] or "[]"
    if "proxyProxies" in supplied or (not data["proxyUrl"] and data["proxyProxies"] != "[]"):
        data["proxyUrl"] = _array(data["proxyProxies"], "PROXY__PROXIES")[0]
    if "pushApnsPrivateKey" in supplied and (
        "BEGIN PRIVATE KEY" not in data["pushApnsPrivateKey"] or not {"pushApnsKeyId", "pushApnsTeamId"} <= supplied
    ):
        sys.exit("APNs требует ключ .p8, ID ключа и команды")
    if "pushFcmCredentialsJson" in supplied:
        obj = _json(data["pushFcmCredentialsJson"], "PUSH__FCM_CREDENTIALS_JSON")
        if not isinstance(obj, dict):
            sys.exit("Для FCM требуется JSON сервисного аккаунта")
        account = cast(dict[str, str], obj)
        if account.get("type") != "service_account" or not all(
            account.get(k) for k in ("project_id", "private_key", "client_email")
        ):
            sys.exit("Для FCM требуется JSON сервисного аккаунта")
        if "pushFcmProjectId" in supplied and data["pushFcmProjectId"] != account["project_id"]:
            sys.exit("Проект FCM не совпадает с сервисным аккаунтом")
        data["pushFcmProjectId"] = account["project_id"]
    if "pushNativeProviders" in supplied and not isinstance(_json(data["pushNativeProviders"], "PUSH__NATIVE_PROVIDERS"), dict):
        sys.exit("PUSH__NATIVE_PROVIDERS должен содержать JSON-объект")
    return data


PROVIDERS = {name.split("__")[1].lower(): name for name in INPUTS
             if name.startswith("LLM__") and name.endswith("__API_KEY")}


def router_inputs(provider: str, *, batch: bool = False) -> dict[str, str]:
    if not batch and provider not in PROVIDERS:
        sys.exit("Укажите одного провайдера из platform-secrets.json")
    config = ROOT / "conf.local.json"
    llm = cast(dict[str, dict[str, object]], json.loads(config.read_bytes())["llm"])
    result: dict[str, str] = {}
    for slug, variable in PROVIDERS.items():
        if not batch and provider != slug:
            continue
        key = llm.get(slug, {}).get("api_key")
        if batch and not key:
            continue
        result[variable] = validate_key(key, variable)
    if not result:
        sys.exit("Нет настроенных ключей провайдеров")
    return result


class RouterOptions(argparse.Namespace):
    provider: str = ""
    gitverse_dir: Path = Path()


def export_router() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("provider", choices=[*PROVIDERS, "all"])
    _ = parser.add_argument("--gitverse-dir", required=True, type=Path)
    args = parser.parse_args(namespace=RouterOptions())
    _ = os.umask(0o077)
    for name, value in router_inputs(args.provider, batch=args.provider == "all").items():
        with (args.gitverse_dir / name).open("x") as output:
            _ = output.write(value)


def operator_inputs() -> dict[str, str]:
    env = dict(os.environ)
    if provider := env.get("ROUTER_PROVIDER"):
        return router_inputs(provider)
    if env.get("AUTH_SBER_FROM_LOCAL") == "1":
        from deploy.scripts.sber_credentials import credentials

        provided = credentials()
        if any(env.get(key) for key in provided):
            sys.exit("Выберите один источник реквизитов Сбер ID")
        return provided
    return {**env, **file_inputs(env)}


if __name__ == "__main__":
    export_router()
