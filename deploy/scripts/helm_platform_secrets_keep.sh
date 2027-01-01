#!/usr/bin/env bash
# Значения platformSecrets для передачи Helm через стандартный ввод.
# POSTGRES_PASSWORD задан — значения из окружения.
# Нет — Secret platform-secrets уже в кластере, его и отдаём в Helm.
# Пустое окружение и отсутствие Secret — ошибка: иначе Helm удалит Secret из релиза.

set -euo pipefail

if [ "${AUTH_SBER_FROM_LOCAL:-}" = "1" ]; then
  cd "$(dirname "$0")/../.."
  exec uv run python -m deploy.scripts.sber_credentials --helm
fi

if [ -n "${POSTGRES_PASSWORD:-}" ]; then
  bash "$(dirname "$0")/helm_platform_secrets_json.sh"
  exit 0
fi

NS="${HELM_NAMESPACE:-${PLATFORM_NS:-platform}}"
export HELM_PLATFORM_SECRET_NS="$NS"
cd "$(dirname "$0")/../.."
# Keep mode must never replace a cluster key with a developer shell's local identity.
unset EXECUTION_TOKEN_PRIVATE_KEY ROUTER_PERMIT_PRIVATE_KEY ROUTER_WARMUP_PRIVATE_KEY
python3 - <<'PY' | uv run python -m deploy.scripts.router_signing
from pathlib import Path
import base64
import json
import os
import subprocess
import sys

namespace = os.environ["HELM_PLATFORM_SECRET_NS"]
completed = subprocess.run(
    ["kubectl", "get", "secret", "platform-secrets", "-n", namespace, "-o", "json"],
    check=False,
    capture_output=True,
    text=True,
)
if completed.returncode != 0:
    sys.stderr.write(
        "нужен POSTGRES_PASSWORD: Secret platform-secrets в кластере не найден\n"
    )
    sys.exit(1)

encoded = json.loads(completed.stdout).get("data")
if not isinstance(encoded, dict):
    sys.stderr.write("Secret platform-secrets без data\n")
    sys.exit(1)

def value(key: str) -> str:
    raw = encoded.get(key)
    if raw is None:
        return ""
    return base64.b64decode(raw).decode()

if value("postgres-password") == "" or value("auth-jwt-secret") == "":
    sys.stderr.write("Secret platform-secrets без postgres-password или auth-jwt-secret\n")
    sys.exit(1)

fields = {
    "postgresPassword": "postgres-password",
    "openfgaApiToken": "openfga-api-token",
    "authJwtSecret": "auth-jwt-secret",
    "executionTokenPrivateKey": "execution-token-private-key",
    "executionTokenPublicKey": "execution-token-public-key",
    "secretsEncryptionKey": "secrets-encryption-key",
    "routerControlToken": "router-control-token",
    "routerInferenceToken": "router-inference-token",
    "routerPermitPrivateKey": "router-permit-private-key",
    "routerPermitPublicKey": "router-permit-public-key",
    "routerWarmupPrivateKey": "router-warmup-private-key",
    "routerWarmupPublicKey": "router-warmup-public-key",
    "hfToken": "hf-token",
    "authYandexClientId": "auth-yandex-client-id",
    "authVkClientId": "auth-vk-client-id",
    "authSberClientId": "auth-sber-client-id",
    "authSberClientSecret": "auth-sber-client-secret",
    "authSberP12Base64": "auth-sber-p12-base64",
    "authSberP12Password": "auth-sber-p12-password",
    "authYandexClientSecret": "auth-yandex-client-secret",
    "authGoogleClientId": "auth-google-client-id",
    "authGoogleClientSecret": "auth-google-client-secret",
    "authGithubClientId": "auth-github-client-id",
    "authGithubClientSecret": "auth-github-client-secret",
    "authAmocrmClientId": "auth-amocrm-client-id",
    "authAmocrmClientSecret": "auth-amocrm-client-secret",
    "authApplePrivateKey": "auth-apple-private-key",
    "authDemoPassword": "auth-demo-password",
    "pushVapidPublicKey": "push-vapid-public-key",
    "pushVapidPrivateKey": "push-vapid-private-key",
    "pushApnsPrivateKey": "push-apns-private-key",
    "pushFcmCredentialsJson": "push-fcm-credentials-json",
    "pushApnsTeamId": "push-apns-team-id",
    "pushApnsKeyId": "push-apns-key-id",
    "pushNativeProviders": "push-native-providers",
    "pushFcmProjectId": "push-fcm-project-id",
    "s3AccessKey": "s3-access-key",
    "s3SecretKey": "s3-secret-key",
    "livekitApiKey": "livekit-api-key",
    "livekitApiSecret": "livekit-api-secret",
    "centrifugoApiKey": "centrifugo-api-key",
    "turnSecret": "turn-secret",
    "onlyofficeJwtSecret": "onlyoffice-jwt-secret",
    "grafanaAdminPassword": "grafana-admin-password",
    "telegramAlertsBotToken": "alerts-telegram-bot-token",
    "telegramAlertsChatId": "alerts-telegram-chat-id",
    "llmOpenrouterBillingApiKey": "llm-openrouter-billing-api-key",
    "llmDeepinfraBillingApiKey": "llm-deepinfra-billing-api-key",
    "llmRequestyBillingApiKey": "llm-requesty-billing-api-key",
    "llmHuggingfaceBillingApiKey": "llm-huggingface-billing-api-key",
    "llmCailaBillingAccountId": "llm-caila-billing-account-id",
    "llmYandexBillingAccountId": "llm-yandex-billing-account-id",
    "llmYandexBillingIamToken": "llm-yandex-billing-iam-token",
    "llmOpenrouterApiKey": "llm-openrouter-api-key",
    "llmOpenrouterApiKeys": "llm-openrouter-api-keys",
    "llmBothubApiKey": "llm-bothub-api-key",
    "llmBothubApiKeys": "llm-bothub-api-keys",
    "llmGroqApiKey": "llm-groq-api-key",
    "llmGroqApiKeys": "llm-groq-api-keys",
    "llmCerebrasApiKey": "llm-cerebras-api-key",
    "llmCerebrasApiKeys": "llm-cerebras-api-keys",
    "llmGoogleApiKey": "llm-google-api-key",
    "llmGoogleApiKeys": "llm-google-api-keys",
    "llmHuggingfaceApiKey": "llm-huggingface-api-key",
    "llmHuggingfaceApiKeys": "llm-huggingface-api-keys",
    "llmNvidiaApiKey": "llm-nvidia-api-key",
    "llmNvidiaApiKeys": "llm-nvidia-api-keys",
    "llmMistralApiKey": "llm-mistral-api-key",
    "llmMistralApiKeys": "llm-mistral-api-keys",
    "llmZaiApiKey": "llm-zai-api-key",
    "llmZaiApiKeys": "llm-zai-api-keys",
    "llmSambanovaApiKey": "llm-sambanova-api-key",
    "llmSambanovaApiKeys": "llm-sambanova-api-keys",
    "llmDeepinfraApiKey": "llm-deepinfra-api-key",
    "llmDeepinfraApiKeys": "llm-deepinfra-api-keys",
    "llmCailaApiKey": "llm-caila-api-key",
    "llmCailaApiKeys": "llm-caila-api-keys",
    "llmAitunnelApiKey": "llm-aitunnel-api-key",
    "llmAitunnelApiKeys": "llm-aitunnel-api-keys",
    "llmRequestyApiKey": "llm-requesty-api-key",
    "llmRequestyApiKeys": "llm-requesty-api-keys",
    "llmCloudRuApiKey": "llm-cloud-ru-api-key",
    "llmCloudRuApiKeys": "llm-cloud-ru-api-keys",
    "llmYandexApiKey": "llm-yandex-api-key",
    "llmYandexApiKeys": "llm-yandex-api-keys",
    "llmYandexFolderId": "llm-yandex-folder-id",
    "sttCloudRuApiKey": "stt-cloud-ru-api-key",
    "ttsCloudRuApiKey": "tts-cloud-ru-api-key",
    "ragEmbeddingApiKey": "rag-embedding-api-key",
    "tinkoffTerminalKey": "tinkoff-terminal-key",
    "tinkoffTerminalPassword": "tinkoff-terminal-password",
    "proxyEnabled": "proxy-enabled",
    "proxyProxies": "proxy-proxies",
    "proxyUrl": "proxy-url",
    "searchTinyfishApiKey": "search-tinyfish-api-key",
    "searchLinkupApiKey": "search-linkup-api-key",
    "searchSerperApiKey": "search-serper-api-key",
    "searchTavilyApiKey": "search-tavily-api-key",
    "mailSystemIspmanagerAuthinfoPassword": "mail-system-ispmanager-authinfo-password",
    "customerAuthTgBotToken": "customer-auth-tg-bot-token",
    "customerAuthTgBotUsername": "customer-auth-tg-bot-username",
    "customerAuthTgWebhookSecret": "customer-auth-tg-webhook-secret",
    "customerAuthMaxAccessToken": "customer-auth-max-access-token",
    "customerAuthMaxBotName": "customer-auth-max-bot-name",
    "customerAuthMaxWebhookSecret": "customer-auth-max-webhook-secret",
    "customerAuthYandexClientId": "customer-auth-yandex-client-id",
    "customerAuthYandexClientSecret": "customer-auth-yandex-client-secret",
    "customerAuthVkClientId": "customer-auth-vk-client-id",
    "customerAuthVkClientSecret": "customer-auth-vk-client-secret",
    "customerAuthSberClientId": "customer-auth-sber-client-id",
    "customerAuthSberClientSecret": "customer-auth-sber-client-secret",
    "customerAuthSmsruApiId": "customer-auth-smsru-api-id",
    "customerAuthSmsruSender": "customer-auth-smsru-sender",
}
payload = {"create": True}
for field, key in fields.items():
    payload[field] = value(key)
if vk_id := os.getenv("AUTH_VK_CLIENT_ID"):
    if not vk_id.isascii() or not vk_id.isdecimal():
        sys.exit("AUTH_VK_CLIENT_ID должен содержать только цифры из поля ID приложения VK ID")
    payload["authVkClientId"] = vk_id
# При смене приложения не смешиваем старый сертификат и новые ключи.
sber = {
    "authSberClientId": os.getenv("AUTH_SBER_CLIENT_ID"),
    "authSberClientSecret": os.getenv("AUTH_SBER_CLIENT_SECRET"),
    "authSberP12Base64": os.getenv("AUTH_SBER_P12_BASE64"),
    "authSberP12Password": os.getenv("AUTH_SBER_P12_PASSWORD"),
}
if any(sber.values()):
    if not all(sber.values()):
        sys.exit("Передайте весь комплект AUTH_SBER_*")
    payload.update(sber)
if payload["proxyEnabled"] == "":
    payload["proxyEnabled"] = "false"
if payload["proxyProxies"] == "":
    payload["proxyProxies"] = "[]"
if payload["proxyUrl"] == "":
    proxies = json.loads(payload["proxyProxies"])
    if isinstance(proxies, list) and proxies and isinstance(proxies[0], str):
        payload["proxyUrl"] = proxies[0]
# Rotate push credentials independently, preserving all other Secret fields.
if path := os.getenv("PUSH_APNS_PRIVATE_KEY_FILE"):
    key = Path(path).read_text()
    if "BEGIN PRIVATE KEY" not in key or not all(os.getenv(k) for k in ("PUSH_APNS_KEY_ID", "PUSH_APNS_TEAM_ID")):
        sys.exit("APNs requires a .p8 file, key ID and team ID")
    payload.update(pushApnsPrivateKey=key, pushApnsKeyId=os.environ["PUSH_APNS_KEY_ID"],
                   pushApnsTeamId=os.environ["PUSH_APNS_TEAM_ID"])
if path := os.getenv("PUSH_FCM_CREDENTIALS_FILE"):
    account = json.loads(Path(path).read_text())
    if account.get("type") != "service_account" or not all(account.get(k) for k in ("project_id", "private_key", "client_email")):
        sys.exit("FCM requires service account JSON")
    payload.update(pushFcmCredentialsJson=json.dumps(account), pushFcmProjectId=account["project_id"])
if path := os.getenv("PUSH_NATIVE_PROVIDERS_FILE"):
    profiles = json.loads(Path(path).read_text())
    if not isinstance(profiles, dict):
        sys.exit("Push profiles must be a JSON object")
    payload["pushNativeProviders"] = json.dumps(profiles)
sys.stdout.write(json.dumps(payload))
PY
