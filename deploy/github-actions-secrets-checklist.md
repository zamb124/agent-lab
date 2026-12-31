# Секреты GitHub Actions для `deploy.yml`

Секреты создаются только в GitHub: **Settings → Secrets and variables → Actions → New repository secret**.  
В git они **не** коммитятся.

## 1. Обязательно для доступа к кластеру

| Имя в GitHub (копировать как есть) | Как получить значение |
|---|---|
| **`KUBECONFIG_B64`** | `bash deploy/scripts/kubeconfig-for-github-actions.sh` — однострочный base64 с `server=https://77.91.94.127:16443`. Голый `microk8s config` даёт `127.0.0.1` и CI с runner не достучится до кластера. |

После добавления перезапустите workflow **Deploy**.

### Генерация kubeconfig на сервере

С master (из корня репозитория на сервере или скопировав скрипт):

```bash
gh secret set KUBECONFIG_B64 --body "$(bash deploy/scripts/kubeconfig-for-github-actions.sh)"
```

Скрипт пишет **одну строку** base64 в stdout (kubeconfig YAML не печатает). Не вставлять вывод `microk8s config` — там `127.0.0.1`.

## 1a. Обязательно для push и pull образов платформы

Job деплоя пушит образы в `linnex.cr.cloud.ru` и создаёт Kubernetes Secret **`linnex-cr-pull`**. Те же имена секретов нужны в GitVerse.

| Имя | Как получить значение |
|---|---|
| **`CLOUD_RU_KEY_ID`** | Key ID доступа к реестру Cloud.ru Evolution Artifact Registry. |
| **`CLOUD_RU_KEY_SECRET`** | Key Secret той же пары. Это не статический API-ключ сервисного аккаунта. |

Если любой из секретов пустой — шаг workflow падает.

## 1c. Локальный pull test-образов (make test-up)

`make test-up` перед `docker-compose-test` вызывает `scripts/testing/ensure_compose_images.py`: exact images сначала ищутся в локальном Docker cache, затем тянутся из `linnex.cr.cloud.ru`, при отсутствии — собираются локально. GitHub CLI, GHCR и scope `read:packages` больше не используются.

| Действие | Когда |
|---|---|
| Авто-login | Если docker ещё не авторизован в `linnex.cr.cloud.ru`, скрипт использует `CLOUD_RU_KEY_ID`/`CLOUD_RU_KEY_SECRET` из окружения или связку ключей `cloudru-linnex` на macOS |
| Ручная проверка | `docker manifest inspect linnex.cr.cloud.ru/agent-lab-base:latest` |
| Push после локальной сборки | `TEST_IMAGES_PUSH=1 make test-up` |
| Принудительная локальная сборка code images | `TEST_IMAGES_FORCE_BUILD=1 make test-up` |

Образ: `linnex.cr.cloud.ru/agent-lab-test-a2a:<content-hash>`. Его предсборка идёт в workflow **Build Test Images** на GitVerse runner `linnex-mac`. Контейнерные `agent-lab-test` и `agent-lab-test-base` удалены: pytest, workers и inference запускаются host-local.

Если exact image уже есть локально, `make test-up` вообще не обращается к registry auth. Offline runner или registry не блокирует разработчика: missing exact image собирается локально.

## 1d. Обязательно для brand DNS и wildcard TLS (Reg.ru API)

Reg.ru API принимает запросы **только с whitelist IP**. Шаг **Setup brand DNS** в CI запускает `setup-brand-dns.sh` **с master-ноды** (Kubernetes Job с `nodeName=master`), egress IP = `77.91.94.127`. В whitelist Reg.ru должен быть **master** `77.91.94.127` (не GitHub Actions runner, не домашний Mac).

| Имя в GitHub | Как получить |
|---|---|
| **`REGRU_USERNAME`** | Логин Reg.ru (личный кабинет). |
| **`REGRU_PASSWORD`** | **API-пароль** из Reg.ru → Настройки → API (не обязательно пароль от аккаунта). |

Без этих секретов deploy **падает** на шагах DNS/TLS. Локальная проверка: `bash deploy/scripts/test-regru-api.sh` (с Mac — IP в whitelist Reg.ru) или `bash deploy/scripts/setup-brand-dns-via-master-job.sh` при настроенном `kubectl`.

## 2. Обязательные для шага «Sync platform-secrets»

Имена должны совпадать с колонкой «Имя в GitHub».

| Имя в GitHub |
|---|
| `POSTGRES_PASSWORD` |
| `OPENFGA_API_TOKEN` |
| `AUTH_JWT_SECRET` |
| `ROUTER_CONTROL_TOKEN` |
| `ROUTER_INFERENCE_TOKEN` при включённом Inference |
| `SECRETS_ENCRYPTION_KEY` |
| `S3_ACCESS_KEY` |
| `S3_SECRET_KEY` |
| `LIVEKIT_API_KEY` |
| `LIVEKIT_API_SECRET` |
| `CENTRIFUGO_API_KEY` |
| `TURN_SECRET` |
| `ONLYOFFICE_JWT_SECRET` |
| `GRAFANA_ADMIN_PASSWORD` |

**Значения:** для OnlyOffice и Grafana задайте достаточно длинные случайные строки (например `openssl rand -hex 32`), один раз сохраните в GitHub Secrets; дальше они попадают в Kubernetes Secret `platform-secrets` как `onlyoffice-jwt-secret` и `grafana-admin-password`.

`OPENFGA_API_TOKEN` → `platform-secrets.openfga-api-token` (`openssl rand -hex 32`).

`CENTRIFUGO_API_KEY` → `platform-secrets.centrifugo-api-key` (`openssl rand -hex 32`). Пустой ключ даёт 401 на `http://centrifugo:8000/api/publish`, и Centrifugo отвечает клиенту RPC `code 100`.

### 2b. OpenFGA pin (автоматически, не GitHub Secrets)

После `helm upgrade` CI / `make k8s-deploy` сам запускает `deploy/scripts/openfga_bootstrap_cluster.sh`:

1. создаёт store (или reuse) + пишет authorization model;
2. пишет канон в Kubernetes Secret `openfga-ids` (`store-id`, `authorization-model-id`);
3. `helm upgrade --reuse-values --set openfga.storeId/authorizationModelId`.

Следующие деплои подхватывают ids из `openfga-ids` (`openfga_load_pinned_ids.sh`) до helm.

Опциональный override в GitHub (редко нужно):

| Имя в GitHub | Назначение |
|---|---|
| `OPENFGA_STORE_ID` | форс Helm `openfga.storeId` (поверх Secret) |
| `OPENFGA_AUTHORIZATION_MODEL_ID` | форс Helm `openfga.authorizationModelId` |

Ручной повтор: `make k8s-openfga-bootstrap` (APPLY=1 по умолчанию).

## 3. Опциональные (workflow допускает пустые)

> **Примечание:** некоторые имена используют `__` (исторически, нотация pydantic), другие — `_`. Это разные реальные имена секретов в GitHub Settings — не переименовывать без синхронного обновления `deploy.yml` и `helm_platform_secrets_json.sh`.

| Имя в GitHub |
|---|
| `HF_TOKEN` |
| `AUTH_YANDEX_CLIENT_ID` / `AUTH_YANDEX_CLIENT_SECRET` |
| `AUTH_VK_CLIENT_ID` | Числовой ID приложения VK ID для входа пользователя с PKCE. |
| `AUTH_SBER_CLIENT_ID` / `AUTH_SBER_CLIENT_SECRET` | Вход в Linnex через Сбер ID. Пара от одного приложения вместе с сертификатом. |
| `AUTH_SBER_P12_BASE64` / `AUTH_SBER_P12_PASSWORD` | Зашифрованный PKCS#12 в Base64 без переводов строк и пароль контейнера. В GitVerse загружать через `bash deploy/scripts/gitverse_sync_ci_secrets.sh --sber`. |
| `AUTH_GOOGLE_CLIENT_ID` / `AUTH_GOOGLE_CLIENT_SECRET` |
| `AUTH_GITHUB_CLIENT_ID` / `AUTH_GITHUB_CLIENT_SECRET` |
| `AUTH_AMOCRM_CLIENT_ID` / `AUTH_AMOCRM_CLIENT_SECRET` |
| `AUTH_APPLE_PRIVATE_KEY` |
| `AUTH_DEMO_PASSWORD` |
| `PUSH__VAPID_PUBLIC_KEY` / `PUSH__VAPID_PRIVATE_KEY` |
| `PUSH__APNS_PRIVATE_KEY` |
| `PUSH__FCM_CREDENTIALS_JSON` / `PUSH__FCM_PROJECT_ID` |
| `LLM__OPENROUTER__API_KEY` / `LLM__BOTHUB__API_KEY` / `LLM__REQUESTY__API_KEY` |
| `LLM__GROQ__API_KEY` / `LLM__GOOGLE__API_KEY` / `LLM__CEREBRAS__API_KEY` |
| `LLM__HUGGINGFACE__API_KEY` / `LLM__NVIDIA__API_KEY` / `LLM__MISTRAL__API_KEY` / `LLM__ZAI__API_KEY` / `LLM__SAMBANOVA__API_KEY` / `LLM__DEEPINFRA__API_KEY` / `LLM__CAILA__API_KEY` / `LLM__YANDEX__API_KEY` / `LLM__YANDEX__FOLDER_ID` |
| `LLM__CLOUD_RU__API_KEY` / `LLM__AITUNNEL__API_KEY` | Ключи моделей Cloud.ru Foundation Models и AITUNNEL |
| `LLM__CLOUD_RU__API_KEYS` / `LLM__AITUNNEL__API_KEYS` | Дополнительные ключи в формате JSON-массива. Эти провайдеры не участвуют в Free. |
| `LLM__OPENROUTER__API_KEYS` / `LLM__BOTHUB__API_KEYS` / `LLM__REQUESTY__API_KEYS` / `LLM__GROQ__API_KEYS` / `LLM__CEREBRAS__API_KEYS` / `LLM__GOOGLE__API_KEYS` / `LLM__HUGGINGFACE__API_KEYS` / `LLM__NVIDIA__API_KEYS` / `LLM__MISTRAL__API_KEYS` / `LLM__ZAI__API_KEYS` / `LLM__SAMBANOVA__API_KEYS` / `LLM__DEEPINFRA__API_KEYS` / `LLM__CAILA__API_KEYS` / `LLM__YANDEX__API_KEYS` | (опционально) дополнительные API ключи для ротации внутри одного провайдера. JSON-массив: `'["sk-1","sk-2","sk-3"]'`. Каждый ключ создаёт отдельного кандидата в free-pool; cooldown одного ключа не блокирует другие ключи того же провайдера. |
| `STT_CLOUD_RU_API_KEY` |
| `MAIL__SYSTEM__ISPMANAGER__AUTHINFO_PASSWORD` |
| `TTS_CLOUD_RU_API_KEY` |
| `RAG_EMBEDDING_API_KEY` |
| `TINKOFF_TERMINAL_KEY` / `TINKOFF_TERMINAL_PASSWORD` | (опционально) интернет-эквайринг Т-Банка: TerminalKey и пароль терминала. Helm `tinkoff-terminal-key` / `tinkoff-terminal-password` → Pod env `PAYMENT_PROVIDERS__PROVIDERS__TINKOFF_MAIN__TERMINAL_KEY` / `__PASSWORD`. |
| `PROXY__ENABLED` / `PROXY__PROXIES` | (опционально) исходящий HTTP(S) прокси платформы: `PROXY__ENABLED` — `true` / `false`; `PROXY__PROXIES` — **одна строка**, JSON-массив URL, например `["http://user:pass@host:3128"]`. Попадает в Kubernetes `platform-secrets` и в Pod env как `PROXY__ENABLED` / `PROXY__PROXIES` (см. `settings.proxy`). |
| `SEARCH__TINYFISH__API_KEY` / `SEARCH__LINKUP__API_KEY` / `SEARCH__SERPER__API_KEY` / `SEARCH__TAVILY__API_KEY` | (опционально) ключи провайдеров Search MCP. Без ключа конкретный provider возвращает typed provider error; provider policy пробует следующий доступный provider. |
| `MAIL__SYSTEM__ISPMANAGER__AUTHINFO_PASSWORD` | (опционально) ISPmanager authinfo для `mail.system` на company `system`. Hosts/user — в `app-conf.k8s-overlay.json`. |
| `CUSTOMER_AUTH_TG_BOT_TOKEN` / `CUSTOMER_AUTH_TG_BOT_USERNAME` / `CUSTOMER_AUTH_TG_WEBHOOK_SECRET` | (опционально) Telegram-бот «Поделиться номером» customer-auth (apex `linnex.io`). Токен/username из BotFather; `WEBHOOK_SECRET` — случайная строка (`openssl rand -hex 32`), её же передаёте в `setWebhook.secret_token`. |
| `CUSTOMER_AUTH_MAX_ACCESS_TOKEN` / `CUSTOMER_AUTH_MAX_BOT_NAME` / `CUSTOMER_AUTH_MAX_WEBHOOK_SECRET` | (опционально) MAX-бот request_contact. Token/name — из MasterBot в MAX; `WEBHOOK_SECRET` — случайная строка для заголовка `X-Max-Bot-Api-Secret`. |
| `CUSTOMER_AUTH_YANDEX_CLIENT_ID` / `CUSTOMER_AUTH_YANDEX_CLIENT_SECRET` | (опционально) Yandex ID OAuth-приложение (oauth.yandex.ru, права «номер телефона»). |
| `CUSTOMER_AUTH_VK_CLIENT_ID` / `CUSTOMER_AUTH_VK_CLIENT_SECRET` | (опционально) VK ID приложение (id.vk.ru, scope `phone`, PKCE). |
| `CUSTOMER_AUTH_SBER_CLIENT_ID` / `CUSTOMER_AUTH_SBER_CLIENT_SECRET` | (опционально) Sber ID OIDC (developers.sber.ru, scope `openid phone`; token/userinfo требуют партнёрский mTLS — см. customers.mdc). |
| `CUSTOMER_AUTH_SMSRU_API_ID` / `CUSTOMER_AUTH_SMSRU_SENDER` | (опционально) SMS.RU фолбек: api_id из sms.ru; `SENDER` — подпись отправителя. Расходы платформы (`daily_budget_rub`). |

**Customer-auth:** значения попадают в `platform-secrets` (`customer-auth-*` ключи) → Pod env `CUSTOMER_AUTH__BRANDS__LINNEX.IO__<PROVIDER>__<FIELD>` → `settings.customer_auth.brands["linnex.io"]`. Пока креды — плейсхолдер `YOUR_*` из conf.json, провайдер не показывается пользователю (`credential_configured`); реальные значения включают метод автоматически, дополнительных флагов не нужно. Callback URL для регистрации у провайдеров: `https://linnex.io/shop/api/v1/public/customer-auth/oauth/{yandex|vk|sber}/callback`; webhooks: `https://linnex.io/shop/api/v1/public/customer-auth/webhooks/{telegram|max}`.


Для допуска Router использует `ROUTER_CONTROL_TOKEN` вместе с Frontend. У Router и Inference отдельный `ROUTER_INFERENCE_TOKEN` для исполнения. Значения должны различаться.

Платформенные ключи Cloud.ru для речи и отдельный ключ эмбеддингов получает только Frontend. В `helm_platform_secrets_json.sh` переменные `STT_CLOUD_RU_API_KEY` и `TTS_CLOUD_RU_API_KEY` задают `stt-cloud-ru-api-key` и `tts-cloud-ru-api-key`. Frontend читает их как `VOICE__STT__CLOUD_RU__API_KEY` и `VOICE__TTS__CLOUD_RU__API_KEY` при допуске запроса Router.

В **`helm_platform_secrets_json.sh`** ключ embedding в платформенный Secret попадает только из **`RAG_EMBEDDING_API_KEY`**; подстановки из **`LLM__OPENROUTER__API_KEY`** нет.

Полное описание назначения — в [`deploy/README.md`](README.md).

## Ключи Router в GitVerse и Kubernetes

GitVerse и production хранят секреты независимо. Локальный `make prod` сохраняет текущие значения `platform-secrets`, если не задано полное окружение деплоя. GitVerse возвращает только метаданные секретов.

Чтобы передать один ключ Requesty из `llm.requesty.api_key` в игнорируемом `conf.local.json`, выполните команды из корня репозитория на версии чарта, развёрнутой в кластере.

```bash
bash deploy/scripts/gitverse_sync_ci_secrets.sh --router requesty
make k8s-secrets-sync ROUTER_PROVIDER=requesty
```

Первая команда обновляет `LLM__REQUESTY__API_KEY` в `zambas/agent-lab`. Авторизация GitVerse берётся из связки ключей macOS. Вторая команда обновляет только `llm-requesty-api-key` через Helm с сохранением остальных значений. После обновления перезапустите по очереди потребителей ключа и дождитесь готовности каждого через `kubectl rollout status`. Для Requesty это `idle-worker`, `flows-worker`, `flows` и `frontend`. Проверьте синхронизацию каталога и выбор модели в Flows.

Для Caila укажите ключ в `llm.caila.api_key` и замените `requesty` на `caila` в нужной команде. Секрет GitVerse называется `LLM__CAILA__API_KEY`, ключ в Kubernetes — `llm-caila-api-key`. Адаптер Caila использует полные имена моделей из своего каталога, например `just-ai/openai-proxy/gpt-4o-mini`.

Провайдеры `cloud_ru`, `aitunnel`, `caila` и `requesty` используются в `flows-worker`, `flows` и `frontend`. Для всех, кроме `cloud_ru`, ключ также нужен в `idle-worker`. Флаг `--router` без имени отправляет в GitVerse ключи Cloud.ru и AITUNNEL, а также Requesty и Caila при наличии. Запуск скрипта без параметров синхронизирует доступ к реестру образов.
