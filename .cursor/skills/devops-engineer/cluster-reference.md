# Справочник кластера

Факты устройства прод-кластера для операций. Нормы — `.cursor/rules/infrastructure.mdc`.

## Нода и сеть

- Одна нода `master` `77.91.94.127` (лейблы `kubernetes.io/hostname=master`, `accelerator=nvidia-gpu`): Postgres, Redis, Loki, Tempo, Grafana, приложения, воркеры, LiveKit, Coturn, OnlyOffice, ingress, `inference`, NVIDIA device plugin, `sandbox` (одноразовые VM Kata).
- На `master` KVM обслуживает отдельный `linnex-containerd`. Доступ pod ограничен сокетом оператора и двумя локальными PVC. Перед выпуском проверь запас памяти и диска, нагрузку БД и лимиты VM.
- Postgres — `postgres.platform.svc.cluster.local:5432` (StatefulSet, PVC 50Gi `microk8s-hostpath`, `postgres.maxConnections`/`sharedBuffers`); Redis — `redis.platform.svc.cluster.local:6379` (PVC 10Gi, AOF).
- DNS: `@` и `*` каждого apex (`linnex.io`, `humanitec.ru`) → `77.91.94.127`, плюс `livekit`, `onlyoffice`, `grafana`, `cdn`, `api`; скрипт — `deploy/scripts/setup-brand-dns.sh`; smoke — `deploy/docs/multi-brand-prod-smoke.md`.

## Чарт

- `templates/`: `01-platform-secrets.yaml`, `02-configmap-app-conf.yaml`, `10-postgres/`, `11-redis/`, `30-apps/`, `40-workers/`, `50-gpu/`, `60-external/` (livekit, livekit-egress, coturn, onlyoffice), `61-centrifugo/` (Centrifugo v6 + `redis-realtime` noeviction), `70-observability/`, `80-ingress/`; источники ConfigMap — `files/`.
- `values.yaml`: `applications.<name>` (порт, реплики, command), `workers.<name>`, `inference`, `livekit`, `coturn`, `onlyoffice`, `observability.*`, `ingress.*`, `platformSecrets`; общий env — `_helpers.tpl::agentlab.appEnv`.
- Frontend — initContainer `extract-static` копирует `/app/static/` в `emptyDir` `shared-static`; npm lazy-чанки (three, echarts и др.) отдаются внутри `apps/<svc>/ui-dist/chunks/`.
- Browser — `http://browser:8009` без Ingress. Отдельный Deployment `chromium-cdp` без токена и секретов принимает CDP по ClusterIP на TCP 9222 только от Browser. Политику исходящего трафика задаёт `proxy.browser`. Для `proxy` обязательны HTTPS-прокси с фиксированными IPv4. Проверять применение правил CNI и ограничения на узле.

## Сетевая проверка Browser

В штатной схеме Browser управляет одним Chromium через внутренний CDP. Разные Pod позволяют ограничить трафик Chromium независимо от сетевого доступа Browser. `make k8s-lint` проверяет единственный экземпляр Chromium, замену без второй реплики и правила сети.

Для проверки CNI сначала сверьте текущий контекст `kubectl config current-context`. Запустите `bash deploy/scripts/browser-acceptance.sh`. На время проверки скрипт запускает дополнительную копию Chromium и два контрольных Pod в отдельном namespace. Резерв для проверки составляет 60 мCPU и 160 МиБ. Используется шаблон платформы без прикладных секретов. Релиз платформы не меняется. При выходе скрипт сверяет UID и дожидается удаления созданного namespace.

Проверяются HTTP-ответ CDP, запрет доступа к CDP постороннему Pod, доступность контрольных адресов, закрытый HTTPS узла и разрешённая пара IP и порта в режиме прокси. В прямом режиме проверяются DNS и TCP до сайта документации Requesty. Успех проверки не подтверждает обработку CONNECT и фильтрацию адресов на внешнем прокси. При замене CNI или узла прогон требуется повторить.

## Ingress и TLS

- `ingress-nginx` + `cert-manager` (ClusterIssuer `letsencrypt-prod`, HTTP-01 для apex); wildcard `*.<apex>` — DNS-01 webhook в тот же Secret `platform-tls` (`deploy/cluster-setup.md`).
- Хосты каждого apex: apex + wildcard → `platform-services` (priority `10`) и `platform-frontend` (`-100`); `livekit.*` → livekit:7880, `onlyoffice.*` → onlyoffice:80, `grafana.*` → grafana:3000 (все `1000`); аннотации `proxy-body-size: 100m`, `proxy-read-timeout: 300s`.
- Grafana: `auth.proxy` (`GF_AUTH_PROXY_HEADER_NAME=X-Auth-User`); аннотация middleware — `<k8s-namespace>-grafana-forward-auth@kubernetescrd` (без префикса namespace роут не создаётся и трафик уходит на landing); второй Ingress `grafana-health` (`/api/health`, Exact, priority `1001`, без middleware).
- PWA-маршруты (`/manifest.json`, `/sw.js`, `/offline.html`, `/.well-known/*`) отдаёт frontend (`register_platform_pwa_routes`).

## GPU

- Для `inference` сверь назначение ноды, запрос `nvidia.com/gpu`, тег GPU-образа и привязку PVC с весами. Проверь отсутствие публичного ingress и доступ к модельным операциям только из Router.
- Сверь показания `nvidia-smi` с бюджетом устройства и активными загрузками. Проверь доступность через консоль Router → `inference.mdc` § Размещение и готовность.

## Observability

- Loki (StatefulSet, 100Gi, `files/loki.yaml`), Tempo (50Gi, `files/tempo.yaml`), Grafana (10Gi), Alloy (DaemonSet, `files/alloy.config`: `discovery.kubernetes role=pod`, метки `namespace`, `pod`, `container`, `service`, `node`; `level` — label, остальные поля — `| json`).
- OTLP — `http://alloy:4317` → Tempo; Derived Field `trace_id` → Tempo.
- Дашборды — `files/dashboards/` (ConfigMap `grafana-dashboards`, в том числе `11-crawl-indexing.json`); алерты — `files/grafana-alerts/` (error rate, service down, 5xx, TaskIQ failures, LLM errors, log contract violations, slow P99, DB latency).

## Деплой

- Релиз: `make prod` (`deploy/scripts/prod.sh`) — сборка отсутствующих `linnex.cr.cloud.ru/agent-lab*:<7sha>`, pre-pull и `helm upgrade --install`, затем `cluster-health.sh`.
- Локально: `make k8s-lint`, `make k8s-template`, `make k8s-deploy IMAGE_TAG=<sha>`, `make k8s-status`, `make k8s-logs SVC=<svc>`, `make k8s-rollback`, `make k8s-uninstall` (PVC сохраняются).
- `KUBECONFIG_B64` — `deploy/scripts/kubeconfig-for-github-actions.sh` (сервер `https://77.91.94.127:16443`).

## Разовая настройка ноды

- `deploy/cluster-setup.md`: `bootstrap-master.sh` (NVIDIA, MicroK8s, аддоны `dns hostpath-storage ingress cert-manager`, лейбл GPU, `harden-ssh.sh`), `bootstrap-nvidia.sh`.
- Whitelist Reg.ru API — `77.91.94.127`; DNS и TLS — `setup-brand-dns.sh`, `setup-wildcard-tls.sh`.

## Приёмка Free и Browser

- Перед выпуском выполнить `make k8s-lint`. На стенде с локальным образом из Helm запустить `uv run python -m scripts.gates.repo.browser_chart deploy/helm/agent-lab --smoke`. Проверка использует изолированную сеть Docker, не скачивает образы и не публикует порты. Проверить выборку Pod по метке `app=chromium-cdp`, действующие сетевые политики и доступ из Browser через `/browser/api/v1/health/cdp`. Отдельно проверить сетевой контроль на узле и изоляцию прокси. Успешный рендер и TCP-проба не подтверждают запрет трафика.
- В кабинете каждого поставщика сверить жёсткий запрет внешних списаний на всех используемых ключах, применимость к параметрам запроса, остаток лимита и срок действия. Уведомления и нулевая цена не заменяют запрет. Сохранить подтверждение в журнале эксплуатации. До проверки не выдавать допуск в Auto.
- Администратор SYSTEM управляет допуском (таблица `free_provider_approvals` в shared) через «Настройки» → «Рейтинг моделей» → «Состояние провайдеров». Указать проверенные лимиты и срок, подтвердить для Auto. Решение общее для всех компаний. Для отзыва использовать «Отозвать подтверждение». Сверить статус и событие `platform_free_models.decision`. Не публиковать ключи и не продлевать подтверждение автоматически.
- При наличии `llm.platform_free_pool.zero_spend[provider]` допуском управляет только конфигурация, даже после истечения срока. Ревизия вычисляется через `core.ai.free_spend.free_connection_revision`. Порядок смены способа управления, формат и квоты описаны в `apps/router/README.md`, раздел «Подтверждение нулевых расходов».
- В журнале Router по `tariff.source=platform_free` сверить `tariff.provider`, `model_id`, `receipt.usage.cost`, `state` и `charged_rub` с отчётом поставщика за тот же интервал. Отсутствие операций либо стоимости не доказывает нулевые расходы. Любое расхождение останавливает приёмку. Отозвать подтверждение у затронутого провайдера и передать расхождение на сверку. Обновление каталога не снимает `charge_review`.
