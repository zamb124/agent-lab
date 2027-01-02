{{/*
Полное имя образа.
*/}}
{{- define "agentlab.imageTag" -}}
{{- $tag := required "agent-lab Helm: задайте image.tag (production: immutable release tag, например short SHA)" .Values.image.tag | toString | trim -}}
{{- if not $tag -}}
{{- fail "agent-lab Helm: задайте image.tag (production: immutable release tag, например short SHA)" -}}
{{- end -}}
{{- if eq $tag "latest" -}}
{{- fail "agent-lab Helm: image.tag=latest запрещён: он ломает SERVER__DEPLOYMENT_VERSION и PWA-инвалидацию статики" -}}
{{- end -}}
{{- $tag -}}
{{- end -}}

{{- define "agentlab.image" -}}
{{- printf "%s:%s" .Values.image.repository (include "agentlab.imageTag" .) -}}
{{- end -}}

{{/*
Платформенные ENV для всех app/worker подов: URL баз, секреты, OAuth, LLM, S3, push, OnlyOffice, OTLP.
Секреты — из Secret platformSecretName. URL баз — через ClusterIP postgres / redis.

*/}}
{{- define "agentlab.appEnv" -}}
- name: PYTHON_GIL
  value: "0"
# GRANIAN_WORKERS=1: для async-ASGI workers>1 запускают N независимых event loops,
# каждый отдельно вызывает ASGI lifespan startup → дублирующая инициализация
# global state (SQLAlchemy/asyncpg pools на разных loops → "got Future attached
# to a different loop", Redis listener "already running"). Scaling между подами —
# `replicas:`. Free-threaded даёт shared interpreter без fork-копирования (lower
# memory), но не множит workers внутри пода для ASGI.
- name: GRANIAN_WORKERS
  value: "1"
- name: GRANIAN_RUNTIME_THREADS
  value: "2"
# Static cache: expires=0 отключает Cache-Control max-age, браузер всегда
# revalidate. Granian отвечает 304 Not Modified по Last-Modified — клиент
# платит ~200 bytes headers вместо full body. Изменения файла видны мгновенно
# после deploy без stale-кэша. Compression (gzip/br) на Traefik снижает
# full transfer на 70%, HTTP/2 multiplexing убирает round-trip latency.
- name: GRANIAN_STATIC_PATH_EXPIRES
  value: "0"
# Prometheus метрики Granian на :9090/metrics: granian_static_requests_handled,
# requests_handled, py_wait_cumulative (на free-threaded build = 0 — наш
# sentinel что GIL реально выключен).
- name: GRANIAN_METRICS_ENABLED
  value: "true"
- name: GRANIAN_METRICS_ADDRESS
  value: "0.0.0.0"
- name: POSTGRES_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: postgres-password
- name: DATABASE__SHARED_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_shared
- name: DATABASE__FLOWS_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_agents
- name: DATABASE__NETWORKLE_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_networkle
- name: DATABASE__SYNC_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_sync
- name: DATABASE__RAG_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_rag
- name: DATABASE__WORKTRACKER_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_worktracker
- name: DATABASE__SECRETS_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_secrets
- name: DATABASE__OFFICE_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_office
- name: DATABASE__TRACING_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_tracing
- name: DATABASE__SEARCH_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_search
- name: DATABASE__WIKI_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_wiki
- name: DATABASE__REALTIME_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_realtime
- name: DATABASE__STOCK_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_stock
- name: DATABASE__SHOP_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_shop
- name: DATABASE__GEO_URL
  value: postgresql+asyncpg://platform_user:$(POSTGRES_PASSWORD)@{{ .Values.appCommonEnv.postgresService }}:{{ .Values.appCommonEnv.postgresPort }}/platform_geo
{{ include "agentlab.openFgaClient" . }}
- name: DATABASE__REDIS_URL
  value: redis://{{ .Values.appCommonEnv.redisService }}:{{ .Values.appCommonEnv.redisPort }}/0
- name: TASKS__BROKER_URL
  value: redis://{{ .Values.appCommonEnv.redisService }}:{{ .Values.appCommonEnv.redisPort }}/1
- name: SERVER__DEBUG
  value: "false"
- name: SERVER__DEPLOYMENT_VERSION
  value: {{ include "agentlab.imageTag" . | quote }}
- name: SERVER__FLOWS_SERVICE_URL
  value: http://{{ .Values.applications.flows.serviceName }}:{{ .Values.applications.flows.port }}
{{- if .Values.appCommonEnv.flowsWebhookPublicBaseUrl }}
- name: SERVER__FLOWS_WEBHOOK_PUBLIC_BASE_URL
  value: {{ .Values.appCommonEnv.flowsWebhookPublicBaseUrl | quote }}
{{- end }}
- name: SERVER__FRONTEND_SERVICE_URL
  value: http://{{ .Values.applications.frontend.serviceName }}:{{ .Values.applications.frontend.port }}
- name: SERVER__NETWORKLE_SERVICE_URL
  value: http://{{ .Values.applications.networkle.serviceName }}:{{ .Values.applications.networkle.port }}
- name: SERVER__RAG_SERVICE_URL
  value: http://{{ .Values.applications.rag.serviceName }}:{{ .Values.applications.rag.port }}
- name: SERVER__SYNC_SERVICE_URL
  value: http://{{ .Values.applications.sync.serviceName }}:{{ .Values.applications.sync.port }}
{{- $worktracker := index .Values.applications "worktracker" }}
{{- if and $worktracker $worktracker.enabled }}
- name: SERVER__WORKTRACKER_SERVICE_URL
  value: http://{{ $worktracker.serviceName }}:{{ $worktracker.port }}
{{- end }}
{{- $secrets := index .Values.applications "secrets" }}
{{- if and $secrets $secrets.enabled }}
- name: SERVER__SECRETS_SERVICE_URL
  value: http://{{ $secrets.serviceName }}:{{ $secrets.port }}
{{- end }}
{{- $wiki := index .Values.applications "wiki" }}
{{- if and $wiki $wiki.enabled }}
- name: SERVER__WIKI_SERVICE_URL
  value: http://{{ $wiki.serviceName }}:{{ $wiki.port }}
{{- end }}
{{- $sandbox := index .Values.applications "sandbox" }}
- name: SERVER__SANDBOX_SERVICE_URL
  value: http://{{ $sandbox.serviceName }}:{{ $sandbox.port }}
{{- $realtime := index .Values.applications "realtime" }}
{{- if and $realtime $realtime.enabled }}
- name: SERVER__REALTIME_SERVICE_URL
  value: http://{{ $realtime.serviceName }}:{{ $realtime.port }}
{{- end }}
{{- $stock := index .Values.applications "stock" }}
{{- if and $stock $stock.enabled }}
- name: SERVER__STOCK_SERVICE_URL
  value: http://{{ $stock.serviceName }}:{{ $stock.port }}
{{- end }}
{{- $shop := index .Values.applications "shop" }}
{{- if and $shop $shop.enabled }}
- name: SERVER__SHOP_SERVICE_URL
  value: http://{{ $shop.serviceName }}:{{ $shop.port }}
{{- end }}
{{- $geo := index .Values.applications "geo" }}
{{- if and $geo $geo.enabled }}
- name: SERVER__GEO_SERVICE_URL
  value: http://{{ $geo.serviceName }}:{{ $geo.port }}
{{- end }}
- name: SERVER__OFFICE_SERVICE_URL
  value: http://{{ .Values.applications.office.serviceName }}:{{ .Values.applications.office.port }}
- name: SERVER__SCHEDULER_SERVICE_URL
  value: http://{{ index .Values.applications "scheduler-api" "serviceName" }}:{{ index .Values.applications "scheduler-api" "port" }}
{{- $browser := index .Values.applications "browser" }}
{{- if and $browser $browser.enabled }}
- name: SERVER__BROWSER_SERVICE_URL
  value: http://{{ $browser.serviceName }}:{{ $browser.port }}
{{- end }}
{{- $search := index .Values.applications "search" }}
{{- if and $search $search.enabled }}
- name: SERVER__SEARCH_SERVICE_URL
  value: http://{{ $search.serviceName }}:{{ $search.port }}
{{- end }}
{{- $voice := index .Values.applications "voice" }}
{{- if and $voice $voice.enabled }}
- name: SERVER__VOICE_SERVICE_URL
  value: http://{{ $voice.serviceName }}:{{ $voice.port }}
{{- end }}
- name: SERVER__ROUTER_SERVICE_URL
  value: http://router:8030
{{- if eq .Values.router.turns "dedicated" }}
- name: SERVER__ROUTER_TURNS_URL
  value: http://router-turns:8030
{{- end }}
{{- if eq .Values.router.local "dedicated" }}
- name: SERVER__ROUTER_LOCAL_URL
  value: http://router-local:8030
{{- end }}
- name: SERVER__PLATFORM_PUBLIC_BASE_URL
  value: https://{{ required "publicBaseHost is required" .Values.publicBaseHost }}
- name: AUTH__JWT_SECRET_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-jwt-secret
- name: SANDBOX_EXEC__EXECUTION_TOKEN_PRIVATE_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: execution-token-private-key
      optional: true
- name: SANDBOX_EXEC__EXECUTION_TOKEN_PUBLIC_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: execution-token-public-key
      optional: true
- name: SECRETS__ENCRYPTION_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: secrets-encryption-key
- name: AUTH__PROVIDERS__YANDEX__CLIENT_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-yandex-client-id
      optional: true
- name: AUTH__PROVIDERS__YANDEX__CLIENT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-yandex-client-secret
      optional: true
- name: AUTH__PROVIDERS__VK__CLIENT_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-vk-client-id
      optional: true
- name: AUTH__PROVIDERS__GOOGLE__CLIENT_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-google-client-id
      optional: true
- name: AUTH__PROVIDERS__GOOGLE__CLIENT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-google-client-secret
      optional: true
- name: AUTH__PROVIDERS__GITHUB__CLIENT_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-github-client-id
      optional: true
- name: AUTH__PROVIDERS__GITHUB__CLIENT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-github-client-secret
      optional: true
- name: AUTH__PROVIDERS__AMOCRM__CLIENT_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-amocrm-client-id
      optional: true
- name: AUTH__PROVIDERS__AMOCRM__CLIENT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-amocrm-client-secret
      optional: true
- name: AUTH__PROVIDERS__APPLE__APPLE_PRIVATE_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-apple-private-key
      optional: true
- name: AUTH__DEMO__PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: auth-demo-password
      optional: true
- name: S3__ACCESS_KEY_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: s3-access-key
- name: S3__SECRET_ACCESS_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: s3-secret-key
- name: PUSH__ENABLED
  value: "true"
- name: PUSH__VAPID_PUBLIC_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: push-vapid-public-key
      optional: true
- name: PUSH__VAPID_PRIVATE_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: push-vapid-private-key
      optional: true
- name: PUSH__VAPID_EMAIL
  value: ops@{{ .Values.domain }}
- name: PUSH__APNS_PRIVATE_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: push-apns-private-key
      optional: true
- name: PUSH__FCM_CREDENTIALS_JSON
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: push-fcm-credentials-json
      optional: true
- name: PUSH__APNS_TEAM_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: push-apns-team-id
      optional: true
- name: PUSH__APNS_KEY_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: push-apns-key-id
      optional: true
- name: PUSH__NATIVE_PROVIDERS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: push-native-providers
      optional: true
- name: PUSH__FCM_PROJECT_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: push-fcm-project-id
      optional: true
- name: CALLS__LIVEKIT_URL
  value: ws://livekit:7880
- name: CALLS__LIVEKIT_PUBLIC_URL
  value: {{ .Values.livekit.publicUrl | quote }}
- name: CALLS__LIVEKIT_API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: livekit-api-key
- name: CALLS__LIVEKIT_API_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: livekit-api-secret
- name: CALLS__TURN_HOST
  value: {{ .Values.domain | quote }}
- name: CALLS__TURN_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: turn-secret
{{- if and .Values.inference.enabled .Values.inference.localChatFallback }}
{{- $config := .Files.Get "files/app-conf.json" | fromJson }}
{{- $models := dig "inference" "infra" "chat_models" (list) $config }}
{{- if not $models }}{{ fail "inference.localChatFallback requires inference.infra.chat_models" }}{{ end }}
- name: LLM__PLATFORM_FREE_POOL__LOCAL_FALLBACK
  value: {{ (first $models).api_model_id | quote }}
{{- end }}
- name: LLM__BOTHUB__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-bothub-api-key
      optional: true
- name: LLM__BOTHUB__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-bothub-api-keys
      optional: true
- name: LLM__OPENROUTER__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-openrouter-api-key
      optional: true
- name: LLM__OPENROUTER__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-openrouter-api-keys
      optional: true
- name: LLM__GROQ__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-groq-api-key
      optional: true
- name: LLM__GROQ__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-groq-api-keys
      optional: true
- name: LLM__CEREBRAS__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-cerebras-api-key
      optional: true
- name: LLM__CEREBRAS__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-cerebras-api-keys
      optional: true
- name: LLM__GOOGLE__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-google-api-key
      optional: true
- name: LLM__GOOGLE__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-google-api-keys
      optional: true
- name: LLM__HUGGINGFACE__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-huggingface-api-key
      optional: true
- name: LLM__HUGGINGFACE__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-huggingface-api-keys
      optional: true
- name: LLM__NVIDIA__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-nvidia-api-key
      optional: true
- name: LLM__NVIDIA__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-nvidia-api-keys
      optional: true
- name: LLM__MISTRAL__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-mistral-api-key
      optional: true
- name: LLM__MISTRAL__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-mistral-api-keys
      optional: true
- name: LLM__ZAI__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-zai-api-key
      optional: true
- name: LLM__ZAI__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-zai-api-keys
      optional: true
- name: LLM__SAMBANOVA__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-sambanova-api-key
      optional: true
- name: LLM__SAMBANOVA__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-sambanova-api-keys
      optional: true
- name: LLM__DEEPINFRA__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-deepinfra-api-key
      optional: true
- name: LLM__DEEPINFRA__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-deepinfra-api-keys
      optional: true
- name: LLM__YANDEX__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-yandex-api-key
      optional: true
- name: LLM__YANDEX__API_KEYS
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-yandex-api-keys
      optional: true
- name: LLM__YANDEX__FOLDER_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: llm-yandex-folder-id
      optional: true
- name: OFFICE__DOCUMENT_SERVER_PUBLIC_URL
  value: {{ .Values.onlyoffice.publicUrl | quote }}
- name: OFFICE__JWT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: onlyoffice-jwt-secret
- name: OFFICE__CALLBACK_PUBLIC_BASE_URL
  value: https://{{ .Values.domain }}
- name: PAYMENT_PROVIDERS__PROVIDERS__TINKOFF_MAIN__TERMINAL_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: tinkoff-terminal-key
      optional: true
- name: PAYMENT_PROVIDERS__PROVIDERS__TINKOFF_MAIN__PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: tinkoff-terminal-password
      optional: true
- name: PROXY__ENABLED
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: proxy-enabled
- name: PROXY__PROXIES
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: proxy-proxies
{{- with .Values.router.httpConnectProviders }}
- name: PROXY__ROUTER__HTTP_CONNECT_PROVIDERS
  value: {{ . | toJson | quote }}
{{- end }}
- name: SEARCH__TINYFISH__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: search-tinyfish-api-key
      optional: true
- name: SEARCH__LINKUP__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: search-linkup-api-key
      optional: true
- name: SEARCH__SERPER__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: search-serper-api-key
      optional: true
- name: SEARCH__TAVILY__API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: search-tavily-api-key
      optional: true
- name: MAIL__SYSTEM__ISPMANAGER__AUTHINFO_PASSWORD
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: mail-system-ispmanager-authinfo-password
      optional: true
{{- /*
  Customer-auth (авторизация покупателей по телефону): креды провайдеров
  платформенные, per-apex через CUSTOMER_AUTH__BRANDS__<APEX>__<PROVIDER>__<FIELD>.
  Плейсхолдер YOUR_* в conf.json = провайдер недоступен; задать реальные
  значения — провайдер включается сам (credential_configured).
*/}}
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__TELEGRAM__BOT_TOKEN
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-tg-bot-token
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__TELEGRAM__BOT_USERNAME
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-tg-bot-username
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__TELEGRAM__WEBHOOK_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-tg-webhook-secret
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__MAX__ACCESS_TOKEN
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-max-access-token
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__MAX__BOT_NAME
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-max-bot-name
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__MAX__WEBHOOK_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-max-webhook-secret
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__YANDEX__CLIENT_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-yandex-client-id
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__YANDEX__CLIENT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-yandex-client-secret
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__VK__CLIENT_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-vk-client-id
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__VK__CLIENT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-vk-client-secret
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__SBER__CLIENT_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-sber-client-id
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__SBER__CLIENT_SECRET
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-sber-client-secret
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__SMSRU__API_ID
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-smsru-api-id
      optional: true
- name: CUSTOMER_AUTH__BRANDS__LINNEX.IO__SMSRU__SENDER
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: customer-auth-smsru-sender
      optional: true
- name: TRACING__OTLP_ENDPOINT
  value: http://alloy:4317
- name: LOGGING__LOKI_QUERY_URL
  value: http://loki:3100
{{- end -}}

{{/*
Конфигурация узла исполнения, каталоги OCI и зависимости редактора.
*/}}
{{- define "agentlab.sandboxExecEnv" -}}
- name: SANDBOX_EXEC__SOCKET
  value: /run/linnex/operator/worker.sock
- name: SANDBOX_EXEC__ENVIRONMENTS_DIR
  value: /opt/linnex/environments
- name: SANDBOX_EXEC__PROGRAMS_DIR
  value: /var/lib/linnex/programs
- name: SANDBOX_EXEC__LSP_CACHE
  value: "/opt/sandbox"
- name: BILLING__BALANCE_ENFORCEMENT_EXEMPT_COMPANY_IDS
  value: "[]"
- name: GOCACHE
  value: "/tmp/go-build-cache"
- name: DOTNET_CLI_HOME
  value: "/tmp/dotnet-home"
- name: DOTNET_SKIP_FIRST_TIME_EXPERIENCE
  value: "1"
- name: DOTNET_CLI_TELEMETRY_OPTOUT
  value: "1"
- name: NUGET_PACKAGES
  value: "/opt/sandbox/dotnet-packages"
{{- end -}}

{{/*
imagePullSecrets для подов с образом платформы (linnex.cr.cloud.ru).
Пустой список — секция не рендерится.
*/}}
{{- define "agentlab.podImagePullSecrets" }}
{{- with .Values.image.pullSecrets }}
imagePullSecrets:
{{- range . }}
  - name: {{ . }}
{{- end }}
{{- end }}
{{- end }}

{{- define "agentlab.confChecksum" -}}
checksum/app-conf: {{ .Files.Get "files/app-conf.json" | sha256sum | quote }}
{{- end -}}

{{- define "agentlab.secretRevision" -}}
{{- with get ((first .).Values.platformSecretRevisions | default dict) (last .) }}
checksum/platform-secrets: {{ . | quote }}
{{- end }}
{{- end -}}

{{/*
Стандартный volumeMount для conf.json (ConfigMap → /app/conf.json).
*/}}
{{- define "agentlab.confVolumeMount" -}}
- name: app-conf
  mountPath: /app/conf.json
  subPath: conf.json
{{- end -}}

{{/*
Стандартный volume для conf.json.
*/}}
{{- define "agentlab.confVolume" -}}
- name: app-conf
  configMap:
    name: {{ .Values.appConfigConfigMap }}
{{- end -}}

{{/*
Универсальный шедулинг пода на конкретную ноду по hostname.
Использование: {{- include "agentlab.nodeSchedule" (list $ "master") | nindent 6 }}
  - nodeName="" или "auto" → nodeSelector не ставится, шедулер выбирает сам (любая нода без taint).
  - nodeName в .Values.gpuNodeNames → добавляется toleration dedicated=gpu:NoSchedule
*/}}
{{- define "agentlab.nodeSchedule" -}}
{{- $ctx      := index . 0 -}}
{{- $nodeName := index . 1 -}}
{{- if and $nodeName (ne $nodeName "auto") -}}
nodeSelector:
  kubernetes.io/hostname: {{ $nodeName | quote }}
{{- if has $nodeName $ctx.Values.gpuNodeNames }}
tolerations:
  - key: dedicated
    operator: Equal
    value: gpu
    effect: NoSchedule
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Init-containers для всех app/worker подов:
  1. wait-postgres — pg_isready на Service postgres:5432 (до 180s).
  2. db-migrate    — `python -m scripts.db.migrate upgrade` для всех сервисных БД.

Oxyde берёт pg_try_advisory_lock на время apply. Параллельный старт подов ждёт:
один пишет 0001_initial в oxyde_migrations, остальные после lock видят запись и выходят.

Использование в Deployment / StatefulSet с доступом к Postgres:
  spec:
    template:
      spec:
        initContainers:
          {{`{{- include "agentlab.dbReadyAndMigrateInitContainers" . | nindent 10 }}`}}
*/}}
{{- define "agentlab.dbReadyAndMigrateInitContainers" -}}
- name: wait-postgres
  image: {{ .Values.postgres.image }}
  imagePullPolicy: IfNotPresent
  env:
    - name: POSTGRES_PASSWORD
      valueFrom:
        secretKeyRef:
          name: {{ .Values.platformSecretName }}
          key: postgres-password
  command:
    - sh
    - -c
    - |
      for i in $(seq 1 90); do
        if PGPASSWORD="$POSTGRES_PASSWORD" pg_isready -h {{ .Values.appCommonEnv.postgresService }} -U platform_user -d postgres -t 2; then
          echo "postgres ready"
          exit 0
        fi
        echo "wait postgres ($i/90)"
        sleep 2
      done
      echo "postgres unavailable after 180s" >&2
      exit 1
- name: db-migrate
  image: {{ include "agentlab.image" . }}
  imagePullPolicy: {{ .Values.image.pullPolicy }}
  command: ["python", "-m", "scripts.db.migrate", "upgrade"]
  env:
    {{- include "agentlab.appEnv" . | nindent 4 }}
  volumeMounts:
    {{- include "agentlab.confVolumeMount" . | nindent 4 }}
{{- end -}}

{{- define "agentlab.ingressPlatformDomains" -}}
{{- if .Values.ingress.platformDomains -}}
{{- toYaml .Values.ingress.platformDomains -}}
{{- else -}}
- apexHost: {{ .Values.ingress.apexHost | quote }}
  wildcardHost: {{ .Values.ingress.wildcardHost | quote }}
{{- end -}}
{{- end -}}


{{/* Private workloads receive only their declared subset of platform settings. */}}
{{- define "agentlab.selectedAppEnv" -}}
{{- $root := index . 0 -}}
{{- $keys := index . 1 -}}
{{- range $variable := (include "agentlab.appEnv" $root | fromYamlArray) }}
{{- if has $variable.name $keys }}
{{- list $variable | toYaml | nindent 0 }}
{{- end }}
{{- end }}
{{- end -}}

{{/* Account reads run on Idle with the same connection revision as Router control. */}}
{{- define "agentlab.routerModelEnv" -}}
{{- $root := index . 0 -}}
{{- $service := index . 1 -}}
{{- $providers := list -}}
{{- if has $service (list "frontend" "flows" "flows-worker" "idle-worker") -}}
{{- $providers = list "requesty" "aitunnel" "caila" "openai" -}}
{{- if ne $service "idle-worker" -}}
{{- $providers = append $providers "cloud_ru" -}}
{{- end -}}
{{- end -}}
{{- if has $service (list "frontend" "idle-worker") }}
{{- with $root.Values.router.httpConnectCatalogs }}
- name: PROXY__ROUTER__HTTP_CONNECT_CATALOGS
  value: {{ . | toJson | quote }}
{{- end }}
{{- range $field := list "OPENROUTER__BILLING_API_KEY" "DEEPINFRA__BILLING_API_KEY" "REQUESTY__BILLING_API_KEY" "HUGGINGFACE__BILLING_API_KEY" "CAILA__BILLING_ACCOUNT_ID" "YANDEX__BILLING_ACCOUNT_ID" "YANDEX__BILLING_IAM_TOKEN" }}
- name: LLM__{{ $field }}
  valueFrom:
    secretKeyRef:
      name: {{ $root.Values.platformSecretName }}
      key: llm-{{ $field | lower | replace "__" "-" | replace "_" "-" }}
      optional: true
{{- end }}
{{- end }}
{{- range $provider := $providers -}}
{{- range $field := list "api_key" "api_keys" }}
- name: LLM__{{ upper $provider }}__{{ upper $field }}
  valueFrom:
    secretKeyRef:
      name: {{ $root.Values.platformSecretName }}
      key: llm-{{ $provider | replace "_" "-" }}-{{ $field | replace "_" "-" }}
      optional: true
{{- end }}
{{- end }}
{{- end -}}

{{- define "agentlab.openFgaClient" -}}
- name: OPENFGA__API_URL
  value: http://openfga:8080
{{- /* Server (Deployment) смотрит openfga.enabled; client authz включаем только с pin ids — иначе CrashLoop на первом деплое до bootstrap. */}}
- name: OPENFGA__ENABLED
  value: {{ if and .Values.openfga.enabled .Values.openfga.storeId .Values.openfga.authorizationModelId }}"true"{{ else }}"false"{{ end }}
- name: OPENFGA__STORE_ID
  value: {{ .Values.openfga.storeId | quote }}
- name: OPENFGA__AUTHORIZATION_MODEL_ID
  value: {{ .Values.openfga.authorizationModelId | quote }}
- name: OPENFGA_API_TOKEN
  valueFrom:
    secretKeyRef:
      name: {{ .Values.platformSecretName }}
      key: openfga-api-token
- name: OPENFGA__API_TOKEN
  value: $(OPENFGA_API_TOKEN)
{{- end -}}

{{/* Immutable namespace shared only by the catalog publisher and the reader. */}}
{{- define "agentlab.routerCatalogRevision" -}}
{{- /* A staged upgrade increments Helm revision once per batch. All batches must agree. */ -}}
{{- $epoch := required "router.catalogGeneration is required" .Values.router.catalogGeneration -}}
{{- $publisher := include "agentlab.secretRevision" (list . "frontend") -}}
{{- $reader := include "agentlab.secretRevision" (list . "router") -}}
{{- $inputs := list .Release.Namespace .Release.Name (include "agentlab.imageTag" .) $epoch $publisher $reader .Values.router.publicationSecretName -}}
{{- with .Values.router.grantsSecretName -}}
{{- $inputs = append $inputs . -}}
{{- end -}}
{{- $inputs | toJson | sha256sum -}}
{{- end -}}

{{- define "agentlab.routerPublication" -}}
{{- with .Values.router.publicationSecretName }}
{{- if not (and $.Values.router.identitySecretName $.Values.router.receiptSecretName) }}
{{- fail "Router publications require identity and receipt secrets" }}
{{- end }}
- name: ROUTER_PUBLICATION_KEY
  valueFrom:
    secretKeyRef:
      name: {{ . | quote }}
      key: router-publication-key
{{- end }}
{{- if .Values.router.applicationOnly }}
{{- fail "Replace router.applicationOnly with router.dedicatedApplications and use the router-applications Service" }}
{{- end }}
{{- range $pool := list "turns" "local" }}
{{- if not (has (index $.Values.router $pool) (list "shared" "standby" "dedicated")) }}
{{- fail (printf "router.%s must be shared, standby or dedicated" $pool) }}
{{- end }}
{{- end }}
{{- if .Values.router.retireShared }}
{{- if not (and .Values.router.dedicatedApplications (eq .Values.router.turns "dedicated") (or (not .Values.inference.enabled) (eq .Values.router.local "dedicated"))) }}
{{- fail "Retiring the common Router requires dedicated readers for applications, signed turns and any enabled local models" }}
{{- end }}
{{- end }}
{{- $local := ne .Values.router.local "shared" }}
{{- if and $local (not .Values.inference.enabled) }}
{{- fail "Local Router requires Inference" }}
{{- end }}
{{- if and (or $local .Values.router.dedicatedApplications (ne .Values.router.turns "shared")) (not .Values.router.publicationSecretName) }}
{{- fail "Standalone Router requires a publication secret" }}
{{- end }}
{{- end }}
