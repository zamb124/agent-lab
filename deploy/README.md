# Деплой Платформы

Платформа разворачивается единым **Helm-чартом** в **MicroK8s** на одной ноде `master` (`77.91.94.127`). GPU (Inference) на той же машине. Всё для деплоя — [`deploy/helm/agent-lab/`](helm/agent-lab/).

См. также:
- [`cluster-setup.md`](cluster-setup.md) — одноразовая настройка нод кластера (MicroK8s install, GPU, лейблы).
- [`scripts/`](scripts/) — идемпотентные shell-скрипты для всех операций над кластером.
- [`infrastructure.mdc`](../.cursor/rules/infrastructure.mdc) — канон инфраструктуры (источник правды).
- [`.cursor/skills/devops-engineer/`](../.cursor/skills/devops-engineer/) — DevOps skill для Cursor (карта компонентов, чек-листы, runbooks).

## Архитектура

```
MicroK8s (одна нода)
└── master (77.91.94.127)         hostname=master, accelerator=nvidia-gpu
    ├── postgres StatefulSet (PVC 50Gi)
    ├── redis StatefulSet (PVC 10Gi)
    ├── application Deployments (flows, frontend, networkle, rag, sync, worktracker, scheduler-api, office, voice, browser, search)
    ├── worker Deployments (flows-worker x2, scheduler, rag-worker, sync-worker, networkle-worker, idle-worker)
    ├── router (ClusterIP, TCP 8030)
    ├── inference (nvidia.com/gpu: 1) + nvidia-device-plugin DaemonSet
    ├── livekit + livekit-egress + coturn DaemonSet (hostNetwork)
    ├── onlyoffice Deployment
    ├── observability: loki, tempo, grafana, alloy
    ├── traefik (ingressClassName=public) + cert-manager
    └── Ingress: platform, livekit, onlyoffice, grafana
```

`ytai.tech` — отдельный хост `84.38.184.105`, не namespace `platform`.

### Inference на master

Router доступен приложениям по `http://router:8030`. При `inference.enabled=false` продолжают работать внешний каталог и внешние поставщики. Внутренний Service Inference доступен только Router на TCP 8014. Prometheus разрешён только TCP 9090. Публичного маршрута к реплике нет. `make k8s-lint` проверяет три конфигурации с CUDA, с CPU и без локальных моделей. В кластере дополнительно проверьте применение NetworkPolicy сетевым плагином.

В [`values.yaml`](helm/agent-lab/values.yaml): `inference.nodeName: master`, `gpuNodeNames: [master]`. Под получает `nvidia.com/gpu: 1`. Taint `dedicated=gpu` не используется.

### Квота публичного поиска

Перед сменой формата гостевой сессии примените [миграцию базы Flows](../migrations/flows/0033_search_reservations.py). Обновляйте frontend и Flows согласованно. При первом переходе остановите выдачу анонимных сессий поиска, дайте ранее выданным сессиям до 15 минут на запуск, дождитесь готовности обеих служб и возобновите выдачу. Старый токен без идентификатора резерва не запустит новый поиск. При откате также меняйте обе службы вместе. Статус принятых заданий проверяйте по исходному taskId.

Счётчики старой суточной квоты в Redis истекают самостоятельно. При первом переходе для уже обращавшихся гостей откроется новое окно. Учтите дополнительный расход за неполные сутки и проверьте остаток квоты после первого запроса. Для авторизованных пользователей это окно не применяется.

### Ключи Router и прогрев моделей

Для приложений, подписанных внешних вызовов и локальных моделей доступны независимые пулы `router-applications`, `router-turns` и `router-local`. [Переключение и откат](../apps/router/README.md#подписанные-запросы-flows-сервисов-и-гостей) выполняются отдельно. Prometheus собирает `/metrics` с каждого пода на порту 8030. Алерт `router-receipts-review` требует сверить журнал при неопределённом исходе, остановке повторной доставки или потере возможности сохранить квитанцию.

Обычный трафик идёт через `router:8030`, пока `/ready` подтверждает доступ к службе допуска. Для прогрева Inference обращается к тем же подам через внутренний Service `router-warmup:8030`. Этот адрес доступен до готовности Frontend. Исполнитель ждёт ответа `/ready/inference` и подписывает запрос на прогрев. Оба адреса ведут в один и тот же Router с одинаковыми проверками доступа.

[Подготовка Secret](scripts/router_signing.py) различает три пары Ed25519. Router получает открытый ключ платформы, собственную пару для разрешений и открытый ключ прогрева. Inference получает открытый ключ разрешений и закрытый ключ прогрева. Пары должны различаться. При первом запуске Helm получает новые пары, при обновлении сохраняет установленные. Режим сохранения игнорирует локальные ключи из окружения. Явная замена возможна при полной синхронизации через `ROUTER_PERMIT_PRIVATE_KEY` и `ROUTER_WARMUP_PRIVATE_KEY`. Ключи передаются через защищённое окружение, формат — 32 байта в base64url без заполнения.

При переходе на этот протокол и при смене ключей приостановите выдачу новых локальных задач и дождитесь завершения активных. Обновите Secret, службу допуска, Router, Inference и вызывающие приложения согласованно. Перезапустите процессы, которые читают ключи при старте. Старые и новые поколения могут отвергать подписи друг друга. Проверьте `/ready`, `/ready/inference`, прогрев, выборку локального каталога и одну учтённую попытку. Перед возобновлением задач сверьте журнал. При возврате восстанавливайте совместимые образы и соответствующие им ключи вместе.

## CI/CD и релиз

Подготовка и проверка каталогов агентов после `make prod` → [agent-distribution](../.cursor/skills/agent-distribution/SKILL.md).

Канон выкатки — **`make prod`** ([`deploy/scripts/prod.sh`](scripts/prod.sh)) на машине с репозиторием, Docker, kubectl, helm и ключом `linnex.cr.cloud.ru` (`CLOUD_RU_KEY_ID` / `CLOUD_RU_KEY_SECRET` или связка ключей `cloudru-linnex` на macOS).

При сборке приложения и Inference скрипт определяет для каждой базы последний коммит основной ветки, изменивший входы её workflow. Реестр должен содержать базу с полным SHA этой ревизии либо с полным SHA выпуска для ручной сборки. Скрипт закрепляет образ по digest. Пока подходящей базы нет, выпуск останавливается до изменения кластера.

**`make base`** проверяет базы CPU и GPU по той же ревизии зависимостей, что и `make prod`. Если реестр подтвердил отсутствие образа, команда собирает его из архива ревизии зависимостей для linux/amd64, публикует под полным SHA в Cloud.ru и повторно читает digest. Ошибки доступа и сети останавливают сборку. Команда не изменяет кластер и не обновляет тег `latest`. При нескольких сетевых интерфейсах `CLOUD_RU_CURL_INTERFACE` задаёт интерфейс для запросов манифестов и токена Cloud.ru. Docker и Kubernetes используют собственные настройки сети.

Для проверки кандидата до выкатки `bash deploy/scripts/prod.sh --publish-images` публикует образы приложения, Router и Inference из HEAD без изменения кластера. После проверки `make prod` использует эти же образы.

Для миграции, несовместимой с прежними процессами записи, сначала проверьте резервную копию и отсутствие активных запросов. Укажите имена Deployment через пробел в `ROLLOUT_DRAIN_WRITERS`. При переходе через Flows 0028 и Sync 0007 используйте `ROLLOUT_DRAIN_WRITERS="flows flows-worker a2a-push-worker sync sync-worker" make prod`. Первая фаза Helm останавливает выбранные старые реплики и дожидается удаления их подов до запуска миграций. Обновлённые API и воркеры возвращаются в приоритетных группах. На время перехода эти сервисы недоступны. После прерывания проверьте статус Helm и повторите ту же команду с тем же коммитом. Уже обновлённые процессы продолжат работу.

`make prod` идемпотентно:

1. берёт immutable тег из первых 7 символов `HEAD`;
2. собирает и пушит в `linnex.cr.cloud.ru` только отсутствующие образы `agent-lab:<sha>`, `agent-lab-router:<sha>`, `agent-lab-gpu:<sha>` и `agent-lab-postgres` по ревизии `deploy/postgres`;
3. делает pre-pull на ноде через Secret `linnex-cr-pull`;
4. Запрашивает ручной запуск Helm в GitVerse. После успешного завершения проверяет кластер через `cluster-health.sh` и выпускает каталоги агентов.

[`deploy.yml`](../.github/workflows/deploy.yml) выполняет только этап Helm на доверенном раннере `linnex-mac`. Нужны HEAD текущей main в GitVerse, доступ к списку имён секретов, раннеров и запуску Actions через `GITVERSE_API_TOKEN` или связку ключей macOS `gitverse-api` для `zambas`. Сборка образов остаётся на машине оператора. Пуш кода и добавление ключа сами по себе релиз не запускают.

Базовые образы `agent-lab-base` и `agent-lab-base-gpu` собираются workflows `build-base.yml` / `build-base-gpu.yml` и тоже пушатся в `linnex.cr.cloud.ru`. Test-compose image `agent-lab-test-a2a:<hash>` предсобирает workflow `build-test-images.yml` на GitVerse runner `linnex-mac`; при offline runner'е `make test-up` собирает отсутствующий exact image локально. `inference` в test-up запускается host-local вместе с остальными сервисами.

Полный список секретов: [`deploy/github-actions-secrets-checklist.md`](github-actions-secrets-checklist.md). Для ручного запуска Helm [скрипт размещения](scripts/build_helm_node_sets.sh) принимает `APPS_NODE` для приложений и Router, `INFERENCE_NODE` для локальных моделей. Параметр `SERVICE_OVERRIDES=router=auto,inference=master` имеет приоритет.

**Локальный `make k8s-deploy`** использует pull secret `linnex-cr-pull`, который создаётся скриптами Cloud.ru/прод-деплоя. Обычный релиз ставит `agent-lab`, `agent-lab-router` и `agent-lab-gpu` с одним `image.tag`. `latest` для платформенного образа запрещён. При заполнении диска от 85% включается сборка мусора kubelet.

При обновлении [rollout.py](scripts/rollout.py) сверяет шаблоны подов с установленной ревизией Helm. В одном этапе меняются не более пяти Deployment приложения. Для ожидающих сервисов чарт получает предыдущие манифесты через stdin, в последней ревизии список удерживаемых сервисов пуст. Первичная установка выполняется за один шаг. Общие ресурсы чарта, включая ConfigMap и Secret, применяются на первом этапе. Изменения схемы и контрактов должны быть совместимы со старым кодом на период перехода.

Перед каждым этапом проверяется номер ревизии. После него Helm ждёт готовности, затем проверяются rollout и публичные маршруты frontend и realtime. При ошибке проверок следующие группы не запускаются. Проверьте `helm history agent-lab -n platform`, статус подов и доступность маршрутов. Если ревизия имеет статус deployed, после устранения причины повторите `make prod` на том же коммите. Уже обновлённые шаблоны пропускаются. Для первого запуска после прерванного обновления нельзя брать промежуточную ревизию как завершённый релиз.

Для проверки локальных копий образов на ноде выполните `make k8s-gpu-prune`. После сверки плана и доступности тегов в реестре `make k8s-gpu-prune APPLY=1` освобождает кэш containerd. Хранятся три последних тега каждого репозитория по времени создания локальной ссылки, активные образы и все ссылки на их digest. Команда не изменяет PVC и реестр. После очистки повторите проверку места и `make k8s-health`.

Никакого `docker compose` в проде. Один helm-релиз. Ошибка **`another operation ... is in progress`**: **`make k8s-helm-clear-pending`**.

## Конфигурация платформы для Helm (ConfigMap)

- **Канон** структуры и значений по умолчанию — только корневой **`conf.json`**.
- **`deploy/helm/agent-lab/files/app-conf.k8s-overlay.json`** — только узкие дельты без Helm ENV. Это **не** блок **`server`** (URL между сервисами там не трогаем — их даёт Helm ENV). Пример: вложенная секция **`services.browser.browser`** (рантайм browser в конфиге приложения), например **`cdp_endpoints.lightpanda: null`**, чтобы в кластере не тащить локальный endpoint из канона.
- **`deploy/helm/agent-lab/files/app-conf.json`** — **генерируется**, в репозитории **не хранится** (`.gitignore`). Перед **`helm template`** / **`helm lint`** / **`helm upgrade`** без целей **`make k8s-*`** нужно выполнить **`make render-helm-app-conf`** и передать **`--set image.tag=<immutable-tag>`**.

Скрипт: **`deploy/scripts/render_helm_app_conf.py`**.

### Состав приложений: Helm и `cluster-health.sh`

Канон процессов локально — **[`scripts/dev/run.py`](../scripts/dev/run.py)** с прямыми entrypoint-ами сервисов и воркеров. В Kubernetes тот же набор задаётся **`deploy/helm/agent-lab/values.yaml`** (`applications`, `workers`, `inference`, внешние блоки).

| Зона | Источник | Проверка после деплоя |
|------|----------|------------------------|
| HTTP-приложения | `applications.*` → Deployments/Services из **`templates/30-apps/`** | Имена в **`EXPECTED_DEPLOYMENTS`** в [`deploy/scripts/cluster-health.sh`](scripts/cluster-health.sh) должны совпадать с включёнными сервисами (включая `secrets`, `wiki`, `worktracker`, `search`) |
| Воркеры TaskIQ | `workers.*` → **`templates/40-workers/`** | Те же имена в **`EXPECTED_DEPLOYMENTS`** (`flows-worker`, `scheduler`, `rag-worker`, `sync-worker`, `networkle-worker`, `networkle-summary-worker`, `idle-worker`, `search-worker`). Health также ловит OOM/`worker-0 is dead` у idle/search |
| Router | `templates/30-apps/router.yaml` | Список обязательных Deployment задаёт аннотация `linnex.io/router-readers` сервиса `router`. [Переключение и возврат](../apps/router/README.md#отключение-общего-router) проверяют отдельно от смены прав. |
| Inference | `inference.*` → `templates/50-gpu/inference.yaml` | Проверка кластера требует реплику, когда у Router задан `ROUTER_INFERENCE_URL` |
| Прочие деплойменты | livekit, onlyoffice, grafana и т.д. в **`templates/60-external/`**, **`70-observability/`** | Уже перечислены в **`EXPECTED_DEPLOYMENTS`** / **`EXPECTED_STATEFULSETS`** / **`EXPECTED_DAEMONSETS`** |

**Правило:** если через values отключаете другой компонент (**`enabled: false`**), синхронно правьте **`deploy/scripts/cluster-health.sh`** (уберите соответствующее имя из ожидаемых списков). Шаблон **`templates/80-ingress/platform-ingress.yaml`** не добавляет правило для выключенного приложения или для **`applications.voice.enabled: false`**, чтобы не оставался backend без Service.

### Первый `helm install`: «invalid ownership metadata» у Secret `platform-secrets`

При существующем релизе [проверка](scripts/helm_precheck_install_secret_conflict.sh) связывает осиротевший Secret с ним через Helm. При первой установке поверх чужого Secret команда останавливается. Уточните владельца и согласуйте перенос, сохранив значения.

## Идемпотентные скрипты (`deploy/scripts/`)

Все операции над кластером — через скрипты с общей библиотекой [`_common.sh`](scripts/_common.sh).
Каждый скрипт безопасен к повторному запуску: `[SKIP]` для уже сделанного, `[DO]` для нового, `[FAIL]` с диагностикой при ошибке.

| Скрипт | Где запускать | Назначение |
|---|---|---|
| [`bootstrap-master.sh`](scripts/bootstrap-master.sh) | master под root | hostname, harden-ssh, NVIDIA (`bootstrap-nvidia.sh`), MicroK8s, аддоны, лейбл GPU |
| [`kubeconfig-for-github-actions.sh`](scripts/kubeconfig-for-github-actions.sh) | локально / master | base64 kubeconfig с `https://77.91.94.127:16443` для `KUBECONFIG_B64` |
| [`bootstrap-nvidia.sh`](scripts/bootstrap-nvidia.sh) | master под root | NVIDIA driver + toolkit + containerd drop-in (exit 10 = reboot) |
| [`setup-wildcard-tls.sh`](scripts/setup-wildcard-tls.sh) | локально / master / CI | `cert-manager-webhook-regru` + ClusterIssuer `letsencrypt-prod-dns01` + Certificate `platform-tls` |
| [`cluster-health.sh`](scripts/cluster-health.sh) | локально / master / CI | Полная проверка: ноды, GPU, поды, PVC, Ingress, Certificate, Postgres, Redis, Loki/Tempo, public health |
| [`node-disk.sh`](scripts/node-disk.sh) | локально через SSH | План, установка, запуск и проверка обслуживания диска узла |
| [`render_helm_app_conf.py`](scripts/render_helm_app_conf.py) | локально / CI | `conf.json` + `files/app-conf.k8s-overlay.json` → `files/app-conf.json` для Helm ConfigMap |
| [`helm_precheck_install_secret_conflict.sh`](scripts/helm_precheck_install_secret_conflict.sh) | CI / `make k8s-deploy` | При первой установке поверх существующего Secret останавливает установку и сохраняет значения |
| [`helm_clear_pending_release.sh`](scripts/helm_clear_pending_release.sh) | локально / CI / master при наличии `kubectl` | Удалить Helm Secret с `status=pending-*` (разблокировать **`another operation is in progress`** без **`helm rollback`**) |
| [`decommission-compose.sh`](scripts/decommission-compose.sh) | локально (SSH на хост) | Полный снос legacy docker compose стека; dry-run по default, `CONFIRM=1` — реально |
| [`cluster-reset.sh`](scripts/cluster-reset.sh) | локально (SSH master) | Полный reset MicroK8s; `CONFIRM=1` — реально. Не запускать на `84.38.184.105` (ytai). |
| [`gpu_prune_release_images.sh`](scripts/gpu_prune_release_images.sh) | локально (SSH master) | Проверить кэш образов приложения, Router и GPU. `make k8s-gpu-prune` |

Обёртки в Makefile: `make k8s-deploy` / `k8s-health` / `k8s-gpu-prune` / `k8s-rollback` / `k8s-uninstall`.

## Где взять ID приложения VK ID

1. Войдите в [кабинет VK ID](https://id.vk.ru/about/business/go/console) под аккаунтом с доступом к приложению. В «Моих приложениях» откройте Web-приложение Linnex. Если его ещё нет, нажмите «Добавить приложение», выберите Web и укажите название Linnex. [Инструкция VK ID](https://id.vk.ru/about/business/go/docs/ru/vkid/latest/vk-id/connection/create-application).
2. Для Web укажите базовый домен `linnex.io` и добавьте доверенный Redirect URL `https://linnex.io/auth/callback/vk` без завершающего слеша. Сохраните изменения. Если это приложение магазина, оставьте также его существующий адрес возврата. Для других доменов зарегистрируйте их собственные адреса.
3. В карточке «Приложение» откройте «Информация о приложении» и скопируйте число из поля «ID приложения». Защищённый и сервисный ключи для этого входа не требуются.
4. Для локального запуска задайте `AUTH__PROVIDERS__VK__CLIENT_ID` в `.env`. Для выпуска передайте то же число в `AUTH_VK_CLIENT_ID` в окружении `make prod`. При использовании существующего Secret значение обновляет только идентификатор входа VK. Если переменную не передать, сохранится прежний ID. Настройка магазина `CUSTOMER_AUTH_VK_CLIENT_ID` независима.
5. Релиз должен включать [миграцию shared 0056](../migrations/shared/0056_vk_login.py). При запуске подов её применяет `db-migrate`. После выпуска проверьте наличие `vk` в `/frontend/api/auth/providers` и завершите вход тестовым аккаунтом.

## Вход по Сбер ID

1. В [кабинете Сбер ID](https://id.sber.ru/profile/b2b/wizard/application) проверьте приложение Linnex, адрес возврата `https://linnex.io/auth/callback/sber` и единственную группу данных `openid`. Для выдачи реквизитов банк должен принять подписанное через ЭДО заявление.
2. В закрытом `conf.local.json` (права `0600`) заполните `auth.providers.sber` из одного приложения. Нужны `client_id`, `client_secret`, зашифрованный PKCS#12 в Base64 без переводов строк в `sber_p12_base64` и пароль в `sber_p12_password`. Не используйте ключи интеграций Customer.
3. Из корня репозитория выполните `bash deploy/scripts/gitverse_sync_ci_secrets.sh --sber`. Скрипт проверяет комплект и срок сертификата перед записью четырёх [секретов GitVerse](github-actions-secrets-checklist.md). Синхронизация не запускает выпуск.
4. При следующем разрешённом `make prod` GitVerse передаст все четыре поля Сбер ID. Для ручной синхронизации из защищённого локального файла есть `AUTH_SBER_FROM_LOCAL=1 make k8s-secrets-sync`. Комплект получает только frontend.
5. Проверьте `GET https://linnex.io/frontend/api/auth/providers`, вход и повторный вход из браузера, возврат на страницу приглашения. Клиенту Desktop нужна версия с разрешённым адресом Сбера. Если комплект отсутствует или сертификат просрочен, Сбер ID скрыт. Для планового отключения задайте `auth.providers.sber.enabled=false` и выпустите конфигурацию без изменения Secret.

## GitVerse Secrets

Обычный релиз получает значения через GitVerse Actions. [Справочник имён](helm/agent-lab/files/platform-secrets.json) содержит только привязки полей. Для первого развёртывания используйте `make k8s-deploy` с заполненным окружением.

### Доступ к кластеру

| Секрет | Что туда положить |
|---|---|
| `KUBECONFIG_B64` | `bash deploy/scripts/kubeconfig-for-github-actions.sh` (server `https://77.91.94.127:16443`, не `127.0.0.1` из `microk8s config`). `gh secret set KUBECONFIG_B64 --body "$(bash deploy/scripts/kubeconfig-for-github-actions.sh)"`. Job деплоя **без** GitHub Environment, чтобы секрет не затенялся пустым Environment-secret с тем же именем. |

### Платформа (передаются в Secret `platform-secrets`)

Вход пользователей по умолчанию ограничен настроенными Яндексом и VK ID. Для режима `auth.foreign_login_mode=disabled_in_ru` проверьте GeoIP и настройте `auth.trusted_proxy_networks` по [плану выпуска](../docs/research/sign-in-and-analytics-plan.md).

| Секрет | Назначение |
|---|---|
| `POSTGRES_PASSWORD` | пароль БД, общий для всех сервисных схем |
| `OPENFGA_API_TOKEN` | preshared key OpenFGA (`platform-secrets.openfga-api-token`); `openssl rand -hex 32` |
| `AUTH_JWT_SECRET` | подпись session JWT |
| `HF_TOKEN` | (опционально) Hugging Face token для inference |
| `AUTH_YANDEX_CLIENT_ID` / `AUTH_YANDEX_CLIENT_SECRET` | OAuth Yandex |
| `AUTH_VK_CLIENT_ID` | Числовой ID приложения VK ID для входа пользователя с PKCE. |
| `AUTH_GOOGLE_CLIENT_ID` / `AUTH_GOOGLE_CLIENT_SECRET` | OAuth Google |
| `AUTH_GITHUB_CLIENT_ID` / `AUTH_GITHUB_CLIENT_SECRET` | OAuth GitHub |
| `AUTH_AMOCRM_CLIENT_ID` / `AUTH_AMOCRM_CLIENT_SECRET` | (опционально) AmoCRM |
| `AUTH_APPLE_PRIVATE_KEY` | (опционально) Sign in with Apple |
| `AUTH_DEMO_PASSWORD` | (опционально) демо-вход |
| `S3_ACCESS_KEY` / `S3_SECRET_KEY` | Учётка S3 API SeaweedFS платформы |
| `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | LiveKit (WebRTC) |
| `TURN_SECRET` | static-auth-secret для coturn |
| `ONLYOFFICE_JWT_SECRET` | OnlyOffice DocumentServer JWT |
| `GRAFANA_ADMIN_PASSWORD` | пароль admin@grafana |
| `TELEGRAM_ALERTS_BOT_TOKEN` / `TELEGRAM_ALERTS_CHAT_ID` | (опционально) доставка Grafana-алертов в Telegram (бот @linnex_alerts_bot → группа LinnexAlerts) |
| `LLM__OPENROUTER__API_KEY` / `LLM__BOTHUB__API_KEY` / `LLM__REQUESTY__API_KEY` | (опционально) LLM провайдеры zero-price catalog |
| `LLM__GROQ__API_KEY` / `LLM__CEREBRAS__API_KEY` / `LLM__GOOGLE__API_KEY` / `LLM__NVIDIA__API_KEY` / `LLM__MISTRAL__API_KEY` / `LLM__ZAI__API_KEY` / `LLM__SAMBANOVA__API_KEY` | (опционально) LLM провайдеры |
| `LLM__HUGGINGFACE__API_KEY` / `LLM__DEEPINFRA__API_KEY` / `LLM__YANDEX__API_KEY` | (опционально) LLM провайдеры |
| `LLM__CLOUD_RU__API_KEY` / `LLM__AITUNNEL__API_KEY` / `LLM__CAILA__API_KEY` | Ключи Foundation Models, AITUNNEL и Caila. Для ротации поддерживается JSON-массив в `API_KEYS`. [Синхронизация с GitVerse](github-actions-secrets-checklist.md#router-gitverse) |
| `ROUTER_CONTROL_TOKEN` | Допуск между Router и Frontend |
| `ROUTER_INFERENCE_TOKEN` | Отдельный токен между Router и Inference |
| `STT_CLOUD_RU_API_KEY` / `TTS_CLOUD_RU_API_KEY` | Платформенная речь Cloud.ru при допуске на Frontend |
| `RAG_EMBEDDING_API_KEY` | (опционально) RAG embeddings (если отличается от LLM) |
| `SEARCH__TINYFISH__API_KEY` / `SEARCH__LINKUP__API_KEY` / `SEARCH__SERPER__API_KEY` / `SEARCH__TAVILY__API_KEY` | (опционально) ключи провайдеров Search MCP |
| `MAIL__SYSTEM__ISPMANAGER__AUTHINFO_PASSWORD` | (опционально) ISPmanager authinfo password для `mail.system` (company `system`); hosts/user — в `app-conf.k8s-overlay.json` |
| `PUSH_VAPID_PUBLIC_KEY` / `PUSH_VAPID_PRIVATE_KEY` | (опционально) Web Push VAPID |
| `PUSH_APNS_PRIVATE_KEY` | (опционально) APNs .p8 |
| `PUSH_FCM_CREDENTIALS_JSON` / `PUSH_FCM_PROJECT_ID` | (опционально) FCM service account |
| `TINKOFF_TERMINAL_KEY` / `TINKOFF_TERMINAL_PASSWORD` | (опционально) интернет-эквайринг Т-Банка |
| `PROXY__ENABLED` / `PROXY__PROXIES` | (опционально) исходящий HTTP(S) прокси (`settings.proxy`): `PROXY__PROXIES` — JSON-массив строк URL, одной строкой в секрете, например `["http://user:pass@host:3128"]` |
| `CUSTOMER_AUTH_TG_BOT_TOKEN` / `CUSTOMER_AUTH_TG_BOT_USERNAME` / `CUSTOMER_AUTH_TG_WEBHOOK_SECRET` | (опционально) Telegram-бот customer-auth «Поделиться номером» (apex `linnex.io`) |
| `CUSTOMER_AUTH_MAX_ACCESS_TOKEN` / `CUSTOMER_AUTH_MAX_BOT_NAME` / `CUSTOMER_AUTH_MAX_WEBHOOK_SECRET` | (опционально) MAX-бот customer-auth request_contact |
| `CUSTOMER_AUTH_YANDEX_CLIENT_ID` / `CUSTOMER_AUTH_YANDEX_CLIENT_SECRET` | (опционально) Yandex ID для customer-auth |
| `CUSTOMER_AUTH_VK_CLIENT_ID` / `CUSTOMER_AUTH_VK_CLIENT_SECRET` | (опционально) VK ID для customer-auth |
| `CUSTOMER_AUTH_SBER_CLIENT_ID` / `CUSTOMER_AUTH_SBER_CLIENT_SECRET` | (опционально) Sber ID для customer-auth (token/userinfo требуют mTLS партнёра) |
| `CUSTOMER_AUTH_SMSRU_API_ID` / `CUSTOMER_AUTH_SMSRU_SENDER` | (опционально) SMS.RU SMS-фолбек customer-auth, расходы платформы |

[`platform_secrets.py`](scripts/platform_secrets.py) объединяет явно переданные значения и текущий Secret. Helm получает данные через stdin. [Как обновить отдельный ключ Router](github-actions-secrets-checklist.md#router-gitverse).

### OpenFGA pin (Helm `--set`, не platform-secrets)

| Секрет | Назначение |
|---|---|
| `OPENFGA_STORE_ID` | опциональный override Helm `openfga.storeId` |
| `OPENFGA_AUTHORIZATION_MODEL_ID` | опциональный override `openfga.authorizationModelId` |

Pin store/model **автоматический** после helm: `openfga_bootstrap_cluster.sh` → Secret `openfga-ids` + `--set`. GitVerse Secrets для ids не обязательны. Ручной повтор pin: `make k8s-openfga-bootstrap`. Tuples после wipe store или смены object key: `make k8s-openfga-backfill`.

## Ручной деплой (без CI)

Нужны **kubectl**, **helm**, **jq** (`brew install jq` / `apt install jq`) — jq собирает JSON секретов для Helm.

```bash
# 1. KUBECONFIG настроен (kubectl get nodes показывает одну ноду master)
kubectl get nodes
# NAME         STATUS   ROLES           AGE
# master       Ready    control-plane   ...

# 2. Экспорт секретов и установка релиза (namespace создаётся `helm --create-namespace`, Secret — шаблон чарта при переданных platformSecrets):
export POSTGRES_PASSWORD=...
export AUTH_JWT_SECRET=...
export S3_ACCESS_KEY=...
export S3_SECRET_KEY=...
export LIVEKIT_API_KEY=...
export LIVEKIT_API_SECRET=...
export TURN_SECRET=...
export ONLYOFFICE_JWT_SECRET=...
export GRAFANA_ADMIN_PASSWORD=...
# Опционально: исходящий прокси (в GitVerse те же значения под именами PROXY__ENABLED / PROXY__PROXIES):
# export PROXY_ENABLED=true
# export PROXY_PROXIES='["http://user:pass@proxy.example:3128"]'
make k8s-deploy IMAGE_TAG=<sha>

# При необходимости обновить только секреты (релиз уже есть):
# source .env.k8s.secrets && make k8s-secrets-sync

# 3. Проверка
make k8s-status
make k8s-logs SVC=frontend
```

## Локальная валидация перед PR

```bash
make k8s-lint       # helm lint
make k8s-template IMAGE_TAG=<sha>   # рендер всех манифестов в stdout
```

## Откат

```bash
make k8s-rollback              # на предыдущую ревизию
helm history agent-lab -n platform   # список ревизий
helm rollback agent-lab <REV> -n platform   # на конкретную
```

## Полное удаление (PVC сохраняются)

```bash
make k8s-uninstall
# удалить PVC вручную, если нужно: kubectl delete pvc -n platform --all
```

## Структура чарта

```
deploy/helm/agent-lab/
├── Chart.yaml
├── values.yaml                 # дефолты (dev-friendly)
├── values-prod.yaml            # production overrides
├── files/                      # ConfigMap источники
│   ├── postgres-init.sql       # CREATE DATABASE для всех 7 сервисов + pgvector
│   ├── app-conf.json           # артефакт: conf.json + overlay (генерация, в git не коммитится)
│   ├── app-conf.k8s-overlay.json
│   ├── loki.yaml
│   ├── tempo.yaml
│   ├── alloy.config            # K8s discovery (вместо docker.sock)
│   ├── onlyoffice-theme.json
│   ├── grafana-datasources.yaml
│   ├── grafana-dashboards.yaml
│   ├── dashboards/             # 10 дашбордов
│   └── grafana-alerts/         # 3 файла (rules, contact-points, policies)
└── templates/
    ├── _helpers.tpl                  # agentlab.appEnv, agentlab.image, agentlab.dbReadyAndMigrateInitContainers
    ├── 01-platform-secrets.yaml      # Secret platform-secrets при platformSecrets.create=true
    ├── 02-configmap-app-conf.yaml
    ├── 10-postgres/                  # StatefulSet + Service + ConfigMap init
    ├── 11-redis/                     # StatefulSet + Service
    ├── 30-apps/
    │   ├── deployments.yaml          # range по values.applications (init-containers wait-postgres + db-migrate)
    │   └── services.yaml
    ├── 40-workers/
    │   └── deployments.yaml          # range по values.workers (init-containers wait-postgres + db-migrate)
    ├── 50-gpu/
    │   ├── inference.yaml             # nodeSelector: accelerator=nvidia-gpu, nvidia.com/gpu: 1
    │   └── nvidia-device-plugin.yaml # NVIDIA k8s-device-plugin DaemonSet
    ├── 60-external/                  # livekit, livekit-egress, coturn DaemonSet, onlyoffice
    ├── 70-observability/             # loki, tempo, grafana, alloy DaemonSet + ServiceAccount/RBAC
    ├── 80-ingress/                   # 4 Ingress: platform, livekit, onlyoffice, grafana (secretName: platform-tls)
    └── NOTES.txt
```

После `helm upgrade` чарт создаёт K8s ресурсы (`make k8s-template | grep '^kind:' | sort | uniq -c`):

```
 20 Deployment   18 Service       11 ConfigMap
  4 StatefulSet   4 Ingress        3 DaemonSet
  2 PersistentVolumeClaim          1 ServiceAccount
  1 ClusterRole   1 ClusterRoleBinding
```

Миграции БД идут как init-containers `wait-postgres` + `db-migrate` (`python -m scripts.db.migrate upgrade`, цепочка `migrations/<db>/NNNN_<name>.py`) в каждом app/worker pod — отдельного Job в чарте нет. Параллельный старт ждёт advisory lock и запись в `oxyde_migrations`.

## Wildcard TLS

Wildcard для primary apex `linnex.io` + `*.linnex.io` и legacy `linnex.io` + `*.linnex.io` выпускается через DNS-01 (cert-manager + [`flant/cert-manager-webhook-regru`](https://github.com/flant/cert-manager-webhook-regru)) и хранится в одном общем Secret `platform-tls`. На него ссылаются все 4 ingress'а. Webhook + ClusterIssuer `letsencrypt-prod-dns01` + Certificate ставит `deploy/scripts/setup-wildcard-tls.sh` (вызывается из CI перед `helm upgrade`). Подробности — [`cluster-setup.md`](cluster-setup.md), multi-brand smoke — [`docs/multi-brand-prod-smoke.md`](docs/multi-brand-prod-smoke.md).
