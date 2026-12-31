#!/usr/bin/env bash
# Печатает JSON для helm --set-json platformSecrets='<stdout>' из переменных окружения.
# jq корректно экранирует переводы строк и кавычки (--set-string с этим ломался).
set -euo pipefail

if [[ -n "${AUTH_VK_CLIENT_ID:-}" && ! "$AUTH_VK_CLIENT_ID" =~ ^[0-9]+$ ]]; then
  echo "AUTH_VK_CLIENT_ID должен содержать только цифры из поля ID приложения VK ID" >&2
  exit 1
fi

if ! command -v jq >/dev/null 2>&1; then
  echo "helm_platform_secrets_json.sh: нужен jq (APT/Homebrew)." >&2
  exit 1
fi

if [ -z "${PROXY_ENABLED:-}" ]; then
  PROXY_ENABLED="false"
fi
if [ -z "${PROXY_PROXIES:-}" ]; then
  PROXY_PROXIES="[]"
fi

read -r EXECUTION_TOKEN_PRIV EXECUTION_TOKEN_PUB < <(
  EXEC_PRIV_IN="${EXECUTION_TOKEN_PRIVATE_KEY:-}" AUTH_JWT_IN="${AUTH_JWT_SECRET:-}" python3 -c '
import base64, hashlib, hmac, os

def b64u_enc(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

def b64u_dec(val: str) -> bytes:
    pad = "=" * (-len(val) % 4)
    return base64.urlsafe_b64decode((val + pad).encode("ascii"))

def ed25519_pub(seed: bytes) -> bytes:
    p = 2**255 - 19
    d = (-121665 * pow(121666, p - 2, p)) % p
    Bx = 15112221349535400772501151409588531511454012693041857206046113283949847762202
    By = 46316835694926478169428394003475163141307993866256225615783033603165251855960
    def add(P, Q):
        (x1, y1, z1, t1), (x2, y2, z2, t2) = P, Q
        A = (y1 - x1) * (y2 - x2) % p
        B = (y1 + x1) * (y2 + x2) % p
        C = t1 * 2 * d * t2 % p
        D = z1 * 2 * z2 % p
        E, F, G, H = (B - A) % p, (D - C) % p, (D + C) % p, (B + A) % p
        return (E * F % p, G * H % p, F * G % p, E * H % p)
    h = bytearray(hashlib.sha512(seed).digest()[:32])
    h[0] &= 248; h[31] &= 127; h[31] |= 64
    s = int.from_bytes(h, "little")
    R, Q = (0, 1, 1, 0), (Bx, By, 1, Bx * By % p)
    while s:
        if s & 1: R = add(R, Q)
        Q = add(Q, Q); s >>= 1
    zi = pow(R[2], p - 2, p)
    x, y = R[0] * zi % p, R[1] * zi % p
    out = bytearray(y.to_bytes(32, "little"))
    out[31] |= (x & 1) << 7
    return bytes(out)

priv_in = os.environ.get("EXEC_PRIV_IN", "").strip()
jwt_in = os.environ.get("AUTH_JWT_IN", "").strip()
if priv_in:
    seed = b64u_dec(priv_in)
    if len(seed) != 32:
        raise SystemExit("EXECUTION_TOKEN_PRIVATE_KEY must decode to 32 raw bytes")
elif jwt_in:
    seed = hmac.new(jwt_in.encode("utf-8"), b"platform.capability.execution_token.ed25519.v1", hashlib.sha256).digest()
else:
    print(" ")
    raise SystemExit(0)
print(f"{b64u_enc(seed)} {b64u_enc(ed25519_pub(seed))}")
'
)

jq -n \
  --arg postgresPassword "${POSTGRES_PASSWORD:-}" \
  --arg openfgaApiToken "${OPENFGA_API_TOKEN:-}" \
  --arg authJwtSecret "${AUTH_JWT_SECRET:-}" \
  --arg executionTokenPrivateKey "${EXECUTION_TOKEN_PRIV:-}" \
  --arg executionTokenPublicKey "${EXECUTION_TOKEN_PUB:-}" \
  --arg secretsEncryptionKey "${SECRETS_ENCRYPTION_KEY:-}" \
  --arg routerControlToken "${ROUTER_CONTROL_TOKEN:-}" \
  --arg routerInferenceToken "${ROUTER_INFERENCE_TOKEN:-}" \
  --arg hfToken "${HF_TOKEN:-}" \
  --arg authYandexClientId "${AUTH_YANDEX_CLIENT_ID:-}" \
  --arg authVkClientId "${AUTH_VK_CLIENT_ID:-}" \
  --arg authYandexClientSecret "${AUTH_YANDEX_CLIENT_SECRET:-}" \
  --arg authGoogleClientId "${AUTH_GOOGLE_CLIENT_ID:-}" \
  --arg authGoogleClientSecret "${AUTH_GOOGLE_CLIENT_SECRET:-}" \
  --arg authGithubClientId "${AUTH_GITHUB_CLIENT_ID:-}" \
  --arg authGithubClientSecret "${AUTH_GITHUB_CLIENT_SECRET:-}" \
  --arg authAmocrmClientId "${AUTH_AMOCRM_CLIENT_ID:-}" \
  --arg authAmocrmClientSecret "${AUTH_AMOCRM_CLIENT_SECRET:-}" \
  --arg authApplePrivateKey "${AUTH_APPLE_PRIVATE_KEY:-}" \
  --arg authDemoPassword "${AUTH_DEMO_PASSWORD:-}" \
  --arg pushVapidPublicKey "${PUSH_VAPID_PUBLIC_KEY:-}" \
  --arg pushVapidPrivateKey "${PUSH_VAPID_PRIVATE_KEY:-}" \
  --arg pushApnsPrivateKey "${PUSH_APNS_PRIVATE_KEY:-}" \
  --arg pushFcmCredentialsJson "${PUSH_FCM_CREDENTIALS_JSON:-}" \
  --arg pushApnsTeamId "${PUSH_APNS_TEAM_ID:-}" \
  --arg pushApnsKeyId "${PUSH_APNS_KEY_ID:-}" \
  --arg pushNativeProviders "${PUSH_NATIVE_PROVIDERS:-}" \
  --arg pushFcmProjectId "${PUSH_FCM_PROJECT_ID:-}" \
  --arg s3AccessKey "${S3_ACCESS_KEY:-}" \
  --arg s3SecretKey "${S3_SECRET_KEY:-}" \
  --arg livekitApiKey "${LIVEKIT_API_KEY:-}" \
  --arg livekitApiSecret "${LIVEKIT_API_SECRET:-}" \
  --arg centrifugoApiKey "${CENTRIFUGO_API_KEY:-}" \
  --arg turnSecret "${TURN_SECRET:-}" \
  --arg onlyofficeJwtSecret "${ONLYOFFICE_JWT_SECRET:-}" \
  --arg grafanaAdminPassword "${GRAFANA_ADMIN_PASSWORD:-}" \
  --arg telegramAlertsBotToken "${TELEGRAM_ALERTS_BOT_TOKEN:-}" \
  --arg telegramAlertsChatId "${TELEGRAM_ALERTS_CHAT_ID:-}" \
  --arg llmOpenrouterBillingApiKey "${LLM__OPENROUTER__BILLING_API_KEY:-}" \
  --arg llmDeepinfraBillingApiKey "${LLM__DEEPINFRA__BILLING_API_KEY:-}" \
  --arg llmRequestyBillingApiKey "${LLM__REQUESTY__BILLING_API_KEY:-}" \
  --arg llmHuggingfaceBillingApiKey "${LLM__HUGGINGFACE__BILLING_API_KEY:-}" \
  --arg llmCailaBillingAccountId "${LLM__CAILA__BILLING_ACCOUNT_ID:-}" \
  --arg llmYandexBillingAccountId "${LLM__YANDEX__BILLING_ACCOUNT_ID:-}" \
  --arg llmYandexBillingIamToken "${LLM__YANDEX__BILLING_IAM_TOKEN:-}" \
  --arg llmOpenrouterApiKey "${LLM__OPENROUTER__API_KEY:-${LLM_OPENROUTER_API_KEY:-}}" \
  --arg llmOpenrouterApiKeys "${LLM__OPENROUTER__API_KEYS:-}" \
  --arg llmBothubApiKey "${LLM__BOTHUB__API_KEY:-${LLM_BOTHUB_API_KEY:-}}" \
  --arg llmBothubApiKeys "${LLM__BOTHUB__API_KEYS:-}" \
  --arg llmGroqApiKey "${LLM__GROQ__API_KEY:-}" \
  --arg llmGroqApiKeys "${LLM__GROQ__API_KEYS:-}" \
  --arg llmCerebrasApiKey "${LLM__CEREBRAS__API_KEY:-}" \
  --arg llmCerebrasApiKeys "${LLM__CEREBRAS__API_KEYS:-}" \
  --arg llmGoogleApiKey "${LLM__GOOGLE__API_KEY:-}" \
  --arg llmGoogleApiKeys "${LLM__GOOGLE__API_KEYS:-}" \
  --arg llmHuggingfaceApiKey "${LLM__HUGGINGFACE__API_KEY:-}" \
  --arg llmHuggingfaceApiKeys "${LLM__HUGGINGFACE__API_KEYS:-}" \
  --arg llmNvidiaApiKey "${LLM__NVIDIA__API_KEY:-}" \
  --arg llmNvidiaApiKeys "${LLM__NVIDIA__API_KEYS:-}" \
  --arg llmMistralApiKey "${LLM__MISTRAL__API_KEY:-}" \
  --arg llmMistralApiKeys "${LLM__MISTRAL__API_KEYS:-}" \
  --arg llmZaiApiKey "${LLM__ZAI__API_KEY:-}" \
  --arg llmZaiApiKeys "${LLM__ZAI__API_KEYS:-}" \
  --arg llmSambanovaApiKey "${LLM__SAMBANOVA__API_KEY:-}" \
  --arg llmSambanovaApiKeys "${LLM__SAMBANOVA__API_KEYS:-}" \
  --arg llmDeepinfraApiKey "${LLM__DEEPINFRA__API_KEY:-}" \
  --arg llmDeepinfraApiKeys "${LLM__DEEPINFRA__API_KEYS:-}" \
  --arg llmCailaApiKey "${LLM__CAILA__API_KEY:-}" \
  --arg llmCailaApiKeys "${LLM__CAILA__API_KEYS:-}" \
  --arg llmYandexApiKey "${LLM__YANDEX__API_KEY:-}" \
  --arg llmYandexApiKeys "${LLM__YANDEX__API_KEYS:-}" \
  --arg llmYandexFolderId "${LLM__YANDEX__FOLDER_ID:-}" \
  --arg sttCloudRuApiKey "${STT_CLOUD_RU_API_KEY:-}" \
  --arg ttsCloudRuApiKey "${TTS_CLOUD_RU_API_KEY:-}" \
  --arg ragEmbeddingApiKey "${RAG_EMBEDDING_API_KEY:-}" \
  --arg tinkoffTerminalKey "${TINKOFF_TERMINAL_KEY:-}" \
  --arg tinkoffTerminalPassword "${TINKOFF_TERMINAL_PASSWORD:-}" \
  --arg proxyEnabled "$PROXY_ENABLED" \
  --arg proxyProxies "$PROXY_PROXIES" \
  --arg proxyUrl "$(echo "$PROXY_PROXIES" | jq -r '.[0] // ""')" \
  --arg searchTinyfishApiKey "${SEARCH__TINYFISH__API_KEY:-}" \
  --arg searchLinkupApiKey "${SEARCH__LINKUP__API_KEY:-}" \
  --arg searchSerperApiKey "${SEARCH__SERPER__API_KEY:-}" \
  --arg searchTavilyApiKey "${SEARCH__TAVILY__API_KEY:-}" \
  --arg mailSystemIspmanagerAuthinfoPassword "${MAIL__SYSTEM__ISPMANAGER__AUTHINFO_PASSWORD:-}" \
  --arg customerAuthTgBotToken "${CUSTOMER_AUTH_TG_BOT_TOKEN:-}" \
  --arg customerAuthTgBotUsername "${CUSTOMER_AUTH_TG_BOT_USERNAME:-}" \
  --arg customerAuthTgWebhookSecret "${CUSTOMER_AUTH_TG_WEBHOOK_SECRET:-}" \
  --arg customerAuthMaxAccessToken "${CUSTOMER_AUTH_MAX_ACCESS_TOKEN:-}" \
  --arg customerAuthMaxBotName "${CUSTOMER_AUTH_MAX_BOT_NAME:-}" \
  --arg customerAuthMaxWebhookSecret "${CUSTOMER_AUTH_MAX_WEBHOOK_SECRET:-}" \
  --arg customerAuthYandexClientId "${CUSTOMER_AUTH_YANDEX_CLIENT_ID:-}" \
  --arg customerAuthYandexClientSecret "${CUSTOMER_AUTH_YANDEX_CLIENT_SECRET:-}" \
  --arg customerAuthVkClientId "${CUSTOMER_AUTH_VK_CLIENT_ID:-}" \
  --arg customerAuthVkClientSecret "${CUSTOMER_AUTH_VK_CLIENT_SECRET:-}" \
  --arg customerAuthSberClientId "${CUSTOMER_AUTH_SBER_CLIENT_ID:-}" \
  --arg customerAuthSberClientSecret "${CUSTOMER_AUTH_SBER_CLIENT_SECRET:-}" \
  --arg customerAuthSmsruApiId "${CUSTOMER_AUTH_SMSRU_API_ID:-}" \
  --arg customerAuthSmsruSender "${CUSTOMER_AUTH_SMSRU_SENDER:-}" \
  '{
    create: true,
    postgresPassword: $postgresPassword,
    openfgaApiToken: $openfgaApiToken,
    authJwtSecret: $authJwtSecret,
    executionTokenPrivateKey: $executionTokenPrivateKey,
    executionTokenPublicKey: $executionTokenPublicKey,
    secretsEncryptionKey: $secretsEncryptionKey,
    routerControlToken: $routerControlToken,
    routerInferenceToken: $routerInferenceToken,
    hfToken: $hfToken,
    authYandexClientId: $authYandexClientId,
    authVkClientId: $authVkClientId,
    authSberClientId: (env.AUTH_SBER_CLIENT_ID // ""),
    authSberClientSecret: (env.AUTH_SBER_CLIENT_SECRET // ""),
    authSberP12Base64: (env.AUTH_SBER_P12_BASE64 // ""),
    authSberP12Password: (env.AUTH_SBER_P12_PASSWORD // ""),
    authYandexClientSecret: $authYandexClientSecret,
    authGoogleClientId: $authGoogleClientId,
    authGoogleClientSecret: $authGoogleClientSecret,
    authGithubClientId: $authGithubClientId,
    authGithubClientSecret: $authGithubClientSecret,
    authAmocrmClientId: $authAmocrmClientId,
    authAmocrmClientSecret: $authAmocrmClientSecret,
    authApplePrivateKey: $authApplePrivateKey,
    authDemoPassword: $authDemoPassword,
    pushVapidPublicKey: $pushVapidPublicKey,
    pushVapidPrivateKey: $pushVapidPrivateKey,
    pushApnsPrivateKey: $pushApnsPrivateKey,
    pushFcmCredentialsJson: $pushFcmCredentialsJson,
    pushApnsTeamId: $pushApnsTeamId,
    pushApnsKeyId: $pushApnsKeyId,
    pushNativeProviders: $pushNativeProviders,
    pushFcmProjectId: $pushFcmProjectId,
    s3AccessKey: $s3AccessKey,
    s3SecretKey: $s3SecretKey,
    livekitApiKey: $livekitApiKey,
    livekitApiSecret: $livekitApiSecret,
    centrifugoApiKey: $centrifugoApiKey,
    turnSecret: $turnSecret,
    onlyofficeJwtSecret: $onlyofficeJwtSecret,
    grafanaAdminPassword: $grafanaAdminPassword,
    telegramAlertsBotToken: $telegramAlertsBotToken,
    telegramAlertsChatId: $telegramAlertsChatId,
    llmOpenrouterBillingApiKey: $llmOpenrouterBillingApiKey,
    llmDeepinfraBillingApiKey: $llmDeepinfraBillingApiKey,
    llmRequestyBillingApiKey: $llmRequestyBillingApiKey,
    llmHuggingfaceBillingApiKey: $llmHuggingfaceBillingApiKey,
    llmCailaBillingAccountId: $llmCailaBillingAccountId,
    llmYandexBillingAccountId: $llmYandexBillingAccountId,
    llmYandexBillingIamToken: $llmYandexBillingIamToken,
    llmOpenrouterApiKey: $llmOpenrouterApiKey,
    llmOpenrouterApiKeys: $llmOpenrouterApiKeys,
    llmBothubApiKey: $llmBothubApiKey,
    llmBothubApiKeys: $llmBothubApiKeys,
    llmGroqApiKey: $llmGroqApiKey,
    llmGroqApiKeys: $llmGroqApiKeys,
    llmCerebrasApiKey: $llmCerebrasApiKey,
    llmCerebrasApiKeys: $llmCerebrasApiKeys,
    llmGoogleApiKey: $llmGoogleApiKey,
    llmGoogleApiKeys: $llmGoogleApiKeys,
    llmHuggingfaceApiKey: $llmHuggingfaceApiKey,
    llmHuggingfaceApiKeys: $llmHuggingfaceApiKeys,
    llmNvidiaApiKey: $llmNvidiaApiKey,
    llmNvidiaApiKeys: $llmNvidiaApiKeys,
    llmMistralApiKey: $llmMistralApiKey,
    llmMistralApiKeys: $llmMistralApiKeys,
    llmZaiApiKey: $llmZaiApiKey,
    llmZaiApiKeys: $llmZaiApiKeys,
    llmSambanovaApiKey: $llmSambanovaApiKey,
    llmSambanovaApiKeys: $llmSambanovaApiKeys,
    llmDeepinfraApiKey: $llmDeepinfraApiKey,
    llmDeepinfraApiKeys: $llmDeepinfraApiKeys,
    llmCailaApiKey: $llmCailaApiKey,
    llmCailaApiKeys: $llmCailaApiKeys,
    llmAitunnelApiKey: ($ENV.LLM__AITUNNEL__API_KEY // ""),
    llmAitunnelApiKeys: ($ENV.LLM__AITUNNEL__API_KEYS // ""),
    llmRequestyApiKey: ($ENV.LLM__REQUESTY__API_KEY // ""),
    llmRequestyApiKeys: ($ENV.LLM__REQUESTY__API_KEYS // ""),
    llmCloudRuApiKey: ($ENV.LLM__CLOUD_RU__API_KEY // ""),
    llmCloudRuApiKeys: ($ENV.LLM__CLOUD_RU__API_KEYS // ""),
    llmYandexApiKey: $llmYandexApiKey,
    llmYandexApiKeys: $llmYandexApiKeys,
    llmYandexFolderId: $llmYandexFolderId,
    sttCloudRuApiKey: $sttCloudRuApiKey,
    ttsCloudRuApiKey: $ttsCloudRuApiKey,
    ragEmbeddingApiKey: $ragEmbeddingApiKey,
    tinkoffTerminalKey: $tinkoffTerminalKey,
    tinkoffTerminalPassword: $tinkoffTerminalPassword,
    proxyEnabled: $proxyEnabled,
    proxyProxies: $proxyProxies,
    proxyUrl: $proxyUrl,
    searchTinyfishApiKey: $searchTinyfishApiKey,
    searchLinkupApiKey: $searchLinkupApiKey,
    searchSerperApiKey: $searchSerperApiKey,
    searchTavilyApiKey: $searchTavilyApiKey,
    mailSystemIspmanagerAuthinfoPassword: $mailSystemIspmanagerAuthinfoPassword,
    customerAuthTgBotToken: $customerAuthTgBotToken,
    customerAuthTgBotUsername: $customerAuthTgBotUsername,
    customerAuthTgWebhookSecret: $customerAuthTgWebhookSecret,
    customerAuthMaxAccessToken: $customerAuthMaxAccessToken,
    customerAuthMaxBotName: $customerAuthMaxBotName,
    customerAuthMaxWebhookSecret: $customerAuthMaxWebhookSecret,
    customerAuthYandexClientId: $customerAuthYandexClientId,
    customerAuthYandexClientSecret: $customerAuthYandexClientSecret,
    customerAuthVkClientId: $customerAuthVkClientId,
    customerAuthVkClientSecret: $customerAuthVkClientSecret,
    customerAuthSberClientId: $customerAuthSberClientId,
    customerAuthSberClientSecret: $customerAuthSberClientSecret,
    customerAuthSmsruApiId: $customerAuthSmsruApiId,
    customerAuthSmsruSender: $customerAuthSmsruSender
  }'
