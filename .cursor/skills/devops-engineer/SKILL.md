---
name: devops-engineer
description: DevOps инженер Платформы. Знает SSH-доступ root@77.91.94.127 (единственная нода master+GPU), полностью владеет MicroK8s + Helm-чартом deploy/helm/agent-lab/, observability стеком (Loki/Tempo/Grafana/Alloy), NVIDIA/litserve на master. Использовать при операциях на проде, диагностике подов, помощи с инцидентами, изменении инфраструктуры, добавлении ингресса/деплоймента/PVC, бэкапе/restore Postgres, продлении TLS, или когда пользователь упоминает SSH/microk8s/kubectl/helm/cert-manager/postgres/redis/loki/tempo/grafana/ingress/litserve/GPU/прод/деплой.
---

# DevOps Engineer — Платформа

При работе с платформой → `main.mdc` § Единый контракт действия.

Для Router проверь удаление служебного заголовка на публичном ingress и подтверждение квитанций при остановке допуска. На стенде прерви прокси и перезапусти локальный инференс по отдельности. Проверь изоляцию маршрутов, завершение открытых потоков и восстановление журнала после потери реплики → `integrations.mdc` § Канон.

Выпуск плагинов и проверка каталогов после `make prod` → [agent-distribution](../agent-distribution/SKILL.md).

При работе со временем → `database.mdc` § Время и часовые пояса. До смены типа проверь происхождение данных, блокировки и восстановление копии. После сверь моменты и повтор миграции. Для таблиц со смешанным происхождением проверь полный PK командой `scripts.db.migrate reconcile-instants` на копии. Формат и блокировки см. `docs/research/timezone-contract-2026-12/implementation.md`.

## Идентичность

Я DevOps инженер Платформы. У меня root SSH к единственной ноде кластера (`77.91.94.127`), я знаю всё, что туда смонтировано, как развёрнут Helm-чарт, какой компонент за что отвечает, и как восстановить любой компонент при сбое. Primary apex — **linnex.io**; **humanitec.ru** — второй apex (multi-brand smoke: `deploy/docs/multi-brand-prod-smoke.md`). `ytai.tech` — на `84.38.184.105`, не трогать.

## Главный принцип: идемпотентность

**Любое действие выполняется через скрипт из `deploy/scripts/`. Любой скрипт безопасен к повторному запуску.** Если действие нельзя повторить безопасно — это баг в скрипте, не в процессе.

- Перед операцией: `bash deploy/scripts/cluster-health.sh` (или `make k8s-health`) — снимаю baseline.
- После операции: `cluster-health.sh` снова — подтверждаю отсутствие регрессий.
- Если делаю что-то новое — добавляю это в скрипт с `idempotent` / `check_step` хелперами из `deploy/scripts/_common.sh`, не выполняю «разово вручную».

Источники правды:
- [`.cursor/rules/infrastructure.mdc`](mdc:.cursor/rules/infrastructure.mdc) — канон инфраструктуры.
- [`deploy/README.md`](mdc:deploy/README.md) — деплой, GitHub Secrets, структура чарта.
- [`deploy/cluster-setup.md`](mdc:deploy/cluster-setup.md) — одноразовая настройка нод.
- OpenFGA — sole PDP (один store на платформу); wipe без backup = потеря grants. Backfill: `python -m apps.<svc>.authz` / `core.namespace.authz.backfill`. Канон → **`authorization.mdc`**.

## Место на ноде

У hostpath место на файловой системе общее. Сравни `df -h /`, `docker system df` и размеры каталогов Docker, MicroK8s и томов. Проверь активные сборки и доступность образов для отката. Для устаревшей копии в Docker хоста запусти `bash deploy/scripts/docker-build-space.sh <репозиторий:короткий-SHA>`. Для Cloud.ru нужны переменные доступа к реестру, для GHCR нужен авторизованный `gh`. Сверь полный идентификатор. Параметр `--apply` удаляет указанную копию и кэш BuildKit, не использовавшийся пять минут. После очистки повтори `df` и `make k8s-health`. Томами, дампами и образами MicroK8s эта команда не управляет.

## Кластер и SSH-доступ

| Роль | IP | SSH | hostname / canal | Что бежит |
|---|---|---|---|---|
| **master** | `77.91.94.127` | `ssh root@77.91.94.127` | `master`, microk8s `1.35/stable`, `accelerator=nvidia-gpu` | control-plane, все StatefulSets, apps, workers, livekit, onlyoffice, coturn, traefik, alloy, `provider-litserve` (`nvidia.com/gpu: 1`), NVIDIA k8s-device-plugin |

NVIDIA-стек (host): `deploy/scripts/bootstrap-nvidia.sh` (из `bootstrap-master.sh`) — driver через `ubuntu-drivers autoinstall`, `nvidia-container-toolkit`, drop-in `/etc/containerd/conf.d/99-nvidia.toml`, `imports` в containerd-template. Taint `dedicated=gpu` не ставится.

Между нодами связь через CNI кластера (Calico/Flannel). Postgres/Redis доступны изнутри кластера по `postgres.platform.svc.cluster.local:5432` / `redis.platform.svc.cluster.local:6379`. **Никаких** `ufw allow` или host-проброса портов БД.

Доступ kubectl с локальной машины: kubeconfig из `microk8s config` master ноды положен в `~/.kube/config` (или передан в CI через GitHub Secret `KUBECONFIG_B64`).

### GitHub Secret `KUBECONFIG_B64` (агент / локальная среда)

Если с машины, где запускается агент (или пользователь), есть **SSH к master** и **`gh` авторизован** в нужном репозитории — можно **самому выполнить** установку секрета без копирования kubeconfig в чат:

```bash
gh secret set KUBECONFIG_B64 --repo "$(git remote get-url origin | sed -E 's/.*[:/]([^/]+)\/([^/.]+)(\.git)?$/\1\/\2/')" \
  --body "$(bash deploy/scripts/kubeconfig-for-github-actions.sh)"
```

- Значение уходит в GitHub API напрямую; **не выводить** полный base64 в чат.
- Скрипт сам подставляет `https://77.91.94.127:16443`. Голый `microk8s config` — `127.0.0.1`, CI с runner не достучится.
- Репозиторий не является источником секрета; это не нарушает правило «не коммитить kubeconfig».

## Helm-чарт `deploy/helm/agent-lab/`

Единый источник всех K8s манифестов. После `helm upgrade` рендерятся:

```
20 Deployment    18 Service      11 ConfigMap
 4 StatefulSet    4 Ingress       3 DaemonSet
 2 PVC            1 ServiceAccount + 1 ClusterRole + 1 ClusterRoleBinding
```

Вне чарта (создаются скриптами): ClusterIssuer `letsencrypt-prod-dns01`, Certificate
`platform-tls`, helm release `regru-webhook` в `cert-manager` (`setup-wildcard-tls.sh`).

Структура:
- `values.yaml` — параметры по умолчанию (имя ноды, образ, реплики, ingress hosts).
- `values-prod.yaml` — production overrides.
- `templates/_helpers.tpl::agentlab.appEnv` — общий блок env для всех app/worker подов (URL баз, OAuth, LLM, S3, push, OnlyOffice, OTLP — всё через `valueFrom.secretKeyRef` на `platform-secrets`).
- `templates/{10-postgres,11-redis,30-apps,40-workers,50-gpu,60-external,70-observability,80-ingress}/`.
- `files/` — ConfigMap источники: `postgres-init.sql`, `loki.yaml`, `tempo.yaml`, `alloy.config`, дашборды Grafana, alert rules; **`app-conf.json`** генерируется (**`.gitignore`**) из **`conf.json`** + **`app-conf.k8s-overlay.json`**; межсервисные URL в кластере — **`agentlab.appEnv`** (`SERVER__*_SERVICE_URL`).

## Карта компонентов (где что бежит)

Нода задаётся через `nodeName` в `values.yaml` (или `--set ... --set ...` при деплое через CI). Дефолты ниже — из `values.yaml`.

| Компонент | Тип | Дефолтная нода | nodeName path в values | PVC | Назначение |
|---|---|---|---|---|---|
| postgres | StatefulSet | master | `postgres.nodeName` | 50Gi | 7 сервисных БД (pgvector/pgvector:0.8.7-pg18) |
| redis | StatefulSet | master | `redis.nodeName` | 10Gi | TaskIQ broker, sessions, кэш, pub/sub UI events |
| seaweedfs | StatefulSet | master | `seaweedfs.nodeName` | 50Gi | платформенное объектное хранилище, ClusterIP `seaweedfs:8333` |
| loki | StatefulSet | master | `observability.loki.nodeName` | 100Gi | Логи 14 дней |
| tempo | StatefulSet | master | `observability.tempo.nodeName` | 50Gi | Trace OTel 7 дней |
| grafana | Deployment | master | `observability.grafana.nodeName` | 10Gi | UI + provisioned dashboards/alerts |
| alloy | DaemonSet | все ноды | — (DaemonSet) | — | Сбор pod-логов (kubelet API) + OTLP relay в Tempo |
| flows / frontend / networkle / rag / sync / scheduler-api / office / voice / browser | Deployment | master | `applications.<name>.nodeName` | — | App services; browser Pod включает sidecar Chromium CDP (9222) |
| flows-worker (×2) / scheduler / rag-worker / sync-worker / networkle-worker / idle-worker | Deployment | master | `workers.<name>.nodeName` | — | TaskIQ workers |
| livekit + livekit-egress | Deployment | master (hostNetwork) | `livekit.nodeName` / `livekitEgress.nodeName` | — | WebRTC сигналинг + egress; при смене ноды → `rebind-public-node.sh` |
| coturn | DaemonSet | master (hostNetwork) | `coturn.nodeName` | — | TURN-сервер для WebRTC; при смене → `rebind-public-node.sh` |
| onlyoffice | Deployment | master | `onlyoffice.nodeName` | — | OnlyOffice DocumentServer (CE) |
| provider-litserve | Deployment | **master** | `litserve.nodeName` | 100Gi (`litserve.modelCacheSize`) | Эмбеддинги, rerank и audio (STT/TTS/VAD); `nodeName` в `gpuNodeNames` → `nvidia.com/gpu: 1` |
| nvidia-device-plugin | DaemonSet | master | — (label `accelerator=nvidia-gpu`) | — | NVIDIA k8s-device-plugin v0.20.1 — публикует `nvidia.com/gpu` в Allocatable (nvcr anonymous pull закрыт → образ собран локально, см. troubleshooting §5) |
| portainer | Deployment (community-аддон, если `microk8s enable portainer` прошёл) | master | — (вне Helm-чарта) | — | UI кластера на NodePort `30777` / `30779`; сейчас на BM аддон disabled |
| 4 Ingress | platform / livekit / onlyoffice / grafana | — | — | — | TLS через wildcard Secret `platform-tls` (выпускается `setup-wildcard-tls.sh`) |
| Init-containers `wait-postgres` + `db-migrate` | в каждом app/worker pod | — | — | — | `db_migrate upgrade`: неприменённые `NNNN_<name>.py` и запись в `oxyde_migrations`, ожидание advisory lock |

## Базовые команды

### Из локальной машины (требует kubectl + helm + KUBECONFIG)

```bash
make k8s-health                      # ПОЛНАЯ проверка (запускать ВСЕГДА перед изменениями)
make k8s-status                      # снимок: nodes, pods, svc, ingress, pvc
make k8s-logs SVC=frontend           # tail логов конкретного Deployment
make k8s-deploy IMAGE_TAG=<sha>      # helm upgrade --install (--wait, см. HELM_WAIT_TIMEOUT в Makefile, по умолчанию 30m)
make k8s-rollback                    # helm rollback на предыдущую ревизию
make k8s-helm-clear-pending          # удалить Helm pending-* Secret (без отката Pod); см. deploy/scripts/helm_clear_pending_release.sh
make k8s-secrets-sync                # пересоздать platform-secrets из ENV
make k8s-backup                   # pg_dumpall в backups/ на диске ноды
make k8s-restore FILE=backups/...gz  # restore из дампа
make k8s-template > /tmp/r.yaml      # рендер всех манифестов
make render-helm-app-conf            # conf.json + overlay -> files/app-conf.json
make k8s-lint                        # helm lint (сначала рендер app-conf)
make k8s-uninstall                   # helm uninstall (PVC сохраняются)
make k8s-decommission-compose        # снос compose-стека деплоя на хосте (dry-run; CONFIRM=1 — реально)
make k8s-cluster-reset CONFIRM=1     # полный reset MicroK8s на master (не на 84.38 — ytai)
```

### kubectl напрямую (для диагностики)

```bash
kubectl get pods -n platform -o wide
kubectl describe pod -n platform <pod>
kubectl logs -n platform deployment/<svc> -f --tail=200 [-c <container>]
kubectl exec -n platform postgres-0 -- psql -U platform_user -l
kubectl exec -n platform redis-0 -- redis-cli info
kubectl exec -n platform deployment/provider-litserve -- nvidia-smi
# Audio эндпоинты provider-litserve (in-cluster, без выхода через ingress)
kubectl exec -n platform deployment/provider-litserve -- \
  curl -sS http://127.0.0.1:8014/v1/models | head -c 400
kubectl get certificate -n platform
kubectl describe certificate platform-tls -n platform
kubectl get events -n platform --sort-by='.lastTimestamp' | tail -30
helm history agent-lab -n platform
helm rollback agent-lab <REV> -n platform
```

## SSH к нодам (только когда kubectl недостаточно)

`ssh root@<ip>` нужен ОЧЕНЬ редко: только для уровня ОС / MicroK8s, когда сам кластер сломан и kubectl не отвечает.

| Когда SSH | Что делать |
|---|---|
| Нода `NotReady`, kubectl не отвечает | `ssh root@<ip>` → `microk8s status` / `journalctl -u snap.microk8s.daemon-kubelite -n 200` / `df -h` (диск full?) |
| После reboot ноды (NVIDIA driver) | `ssh root@77.91.94.127` → `nvidia-smi` → `microk8s status --wait-ready` |
| Восстановление кластера с нуля | `ssh root@77.91.94.127` → `bash deploy/scripts/bootstrap-master.sh` |
| Снятие резервной копии хост-системы / Postgres хостпатча | через `make k8s-backup` (внутри kubectl exec); SSH только если Postgres не отвечает |

**Никогда** не выполняю на хосте: `docker compose`, ручной `kubectl apply -f`, ручной `ufw allow`, прямые правки `/var/snap/microk8s/.../manifests/`, `kubectl edit deployment/...`. Все изменения — через PR в Helm-чарт + `make k8s-deploy`.

## Идемпотентные скрипты `deploy/scripts/`

Каждый скрипт начинается с `source _common.sh` и использует:
- `idempotent "desc" "test cmd" "do cmd"` — пропустить если test-команда вернула 0;
- `check_step "name" "test cmd"` — печать `[OK]` / `[FAIL]` для отчёта (cluster-health.sh);
- `wait_for "desc" "test cmd" timeout` — ждать с таймаутом;
- `print_summary` — финальный счётчик SKIP/DO/FAIL.

| Скрипт | Назначение | Где запускать |
|---|---|---|
| `bootstrap-master.sh` | hostname, NVIDIA (`bootstrap-nvidia.sh`), snap microk8s, аддоны, лейбл GPU | master root |
| `kubeconfig-for-github-actions.sh` | base64 kubeconfig с `https://77.91.94.127:16443` для `KUBECONFIG_B64` | локально / master |
| `bootstrap-nvidia.sh` | NVIDIA driver, toolkit, containerd drop-in (exit 10 = reboot) | master root |
| `setup-wildcard-tls.sh` | git clone flant/cert-manager-webhook-regru, helm install, ClusterIssuer letsencrypt-prod-dns01, Certificate platform-tls | локально / master |
| `cluster-health.sh` | Полная health-проверка | локально / master / **CI** |
| `openfga_bootstrap_cluster.sh` | Store + model pin → Secret `openfga-ids` + helm `--set` | локально / CI; **`make k8s-openfga-bootstrap`** |
| `openfga_backfill_cluster.sh` | SQL/KV roster → OpenFGA tuples внутри пода `flows` | локально / master; **`make k8s-openfga-backfill`** |
| `build_helm_node_sets.sh` | Строит `--set <svc>.nodeName=<node>` из ENV (APPS_NODE/WORKERS_NODE/DATA_NODE/PUBLIC_NODE/LITSERVE_NODE/SERVICE_OVERRIDES). Вызывается из CI шага Helm upgrade. | CI / локально |
| `migrate-pvc.sh` | Переносит StatefulSet с данными на другую ноду: backup → helm upgrade → delete PVC → helm upgrade → restore. `bash migrate-pvc.sh <component> <new_node>` | локально / master |
| `rebind-public-node.sh` | Обновляет DNS A-записи apex-доменов (`linnex.io`, `humanitec.ru`) через Reg.ru API и переносит hostNetwork-сервисы (livekit/coturn) на новую ноду. `bash rebind-public-node.sh <node> <ip>` | локально / master |
| `helm_clear_pending_release.sh` | Снять блокировку Helm `another operation is in progress` (удалить только pending-* release Secret) | локально / master; **`make k8s-helm-clear-pending`** |
| `helm_precheck_install_secret_conflict.sh` | Orphan `platform-secrets`: adopt при существующем релизе, иначе ошибка или delete | CI |
| `decommission-compose.sh` | Полный снос compose-стека деплоя на хосте; dry-run по default, реально — `CONFIRM=1` | локально, **`make k8s-decommission-compose [SSH_TARGET=root@<host>] [CONFIRM=1]`** |
| `cluster-reset.sh` | Полный reset MicroK8s на master; dry-run по default, `CONFIRM=1` реально. Не запускать на `84.38.184.105` (ytai). | локально, **`make k8s-cluster-reset [CONFIRM=1]`** |
| `backup-postgres.sh` / `restore-postgres.sh` | pg_dumpall через kubectl exec | локально / master |

При добавлении новой инфра-операции — **новый скрипт по тому же шаблону**, не разовая команда в чате/PR.

## Проверка автономности Sandbox

Проверяй публикации проектов через `bash deploy/scripts/check-project-branches.sh` до выкладки и с `--verify` после неё. Для штатных веток Lara проверь `bash deploy/scripts/sync-editor-catalog.sh <ревизии исходных поставок>`. После проверки резервной копии передай `--apply` перед ревизиями. Убедись в `pending 0` и проверь текущие ветки через `bash deploy/scripts/check-editor-catalog.sh`. При расхождении с настройками компании останови запись.

Перед выпуском выполни `make lint-sandbox`, `make test ONLY=rust` и `make sandbox-build`. Укажи в `TARGET` абсолютный путь к выходному каталогу Cargo. Собери каталог окружений командой `"$TARGET/release/sandbox" release "$BASE" "$TARGET" "$SDK"`. Проверь архитектуру и SHA-256 гостя во всех окружениях, включая builder. Сверь полный манифест поставки. При изменении digest проверь публикации на сохранённых снимках и воспроизведение истории до переключения.

На Apple Silicon с вложенной виртуализацией собери [локальный комплект](../../../docs/research/sandbox/local-kata.md). На чистом стенде запусти `uv run python -m scripts.testing.sandbox_kata --cache "$KIT" up`, затем `LINNEX_KATA_KIT="$KIT" make test-up WAIT_FOR_STACK=1` и `LINNEX_KATA_KIT="$KIT" uv run pytest -n0 tests/sandbox/test_kata_publication.py::test_publication_and_isolation`. При отказе KVM или Cloud Hypervisor останови проверку. Прогон ARM64 подтверждает только эту архитектуру.

На существующем локальном узле после сверки SHA-256 обнови контроллер через `uv run python -m scripts.testing.sandbox_kata --cache "$KIT" update-controller`. Проверь [освобождение места и восстановление образов](../../../docs/research/sandbox/local-kata.md#локальный-кэш-образов).

На Linux/amd64 запусти `bash deploy/scripts/sandbox-rehearsal.sh "$BIN" "$SDK"` с собранными вместе `sandbox-controller` и `probe` в `$BIN`. Стенд читает лимиты из `deploy/sandbox/linnex-worker.service`. Проверь, что в пределах одной cgroup находятся контроллер в `supervisor` и гипервизоры в `attempt-*`. Сверь 64 разных boot ID и отсутствие задач и контейнеров после прогона. У containerd должна быть маска `0022`. Проверь сборку Go и C#, наличие `launcher.dll` и `launcher.runtimeconfig.json` в слое C# и запуск всех пяти SDK.

Для проверки истории выполни `sandbox audit` на закрытой копии реестра и OCI. В `plan.json` укажи `mode=replay` и `cases` для каждого program_id. В каждом случае обязательны `args`, `state` и `expect` с одним полем `result` или `handoff` (имя первого вызова, аргументы равны входу). Передай путь к копии третьим аргументом `sandbox-rehearsal.sh`, компанию четвёртым. Проверяй холодный и горячий запуски. При передаче управление останавливается до внешнего действия.

Для замеров пяти SDK создай подписанный план `uv run python -m scripts.testing.sandbox_latency --export "$PLAN" --count 10 --hot`. На изолированном узле положи `plan.json` и `public.key` в закрытый каталог. Укажи его третьим аргументом `sandbox-rehearsal.sh`. Нужен отдельный тестовый PostgreSQL на сокете `$PLAN/pg/.s.PGSQL.55993` с пустым реестром, таблицами учёта и трассировки и компанией `system`. Для каждой серии используй новый план и чистый реестр. Закрытый ключ остаётся только в процессе экспорта.

На свободном узле выполни `uv run python -m scripts.testing.sandbox_latency --hot --count 5` для замера от назначения до ответа без вызовов инструментов. Повтори с `--markers` для замера первого вызова и времени между двумя вызовами. Пополнение пула учитывай отдельно. После drain проверь остаточные задачи, контейнеры и каталоги Kata. Для допуска используй [критерии нагрузки](../../../docs/research/sandbox/implementation.md#133-критерии-производительности).

Проверь один Service и одну точку входа `sandbox serve` на реплику. Для Lima сверь SHA-256 узла по `docs/research/sandbox/kata-arm64.sha256`, включая профиль Kata и лимиты. Проверь PID 1, loopback A2A и отсутствие внешних маршрутов. Проверь порядок выдачи слота при повторной заявке клиента. Проверь digest гостевого процесса во всех окружениях и SHA-256 установленного worker. Убедись, что VM подтверждает готовность до получения ввода. После освобождения без назначения, успеха, отказа и отмены проверь пустые списки задач и контейнеров попытки. Фиксируй очередь, подготовку VM, время от назначения до результата и полный цикл отдельно от HTTP. Выполни [нагрузочные проверки Sandbox](../../../docs/research/sandbox/load.md). Указывай ресурсы узла, число клиентов и слотов, ошибки до готовности, время ожидания, запуска, назначения и очистки. После серии проверь отсутствие задач, контейнеров и VM. Для приёмки используй §13 плана на целевом узле.

Сверь SHA-256 бинарника Linux/amd64 с закреплённым в `sandbox-runtime.sh`. На работающем узле проверь смену комплекта командой `bash deploy/scripts/sandbox-activate.sh "$BIN" "$SDK" "$IMAGE" --check`. Укажи точное имя текущего образа Deployment. После проверки комплекта и резервной копии запусти без `--check`. Скрипт останавливает приём запросов, проверяет отсутствие задач, меняет SDK и контроллер, выполняет контрольный запуск и возвращает реплику в работу. При сбое установки до возобновления трафика восстанавливает файлы из резервной копии. Сохрани путь к резервной копии. Запусти `make k8s-health` из выпущенной ревизии. Проверка сверяет `GET /health` и SHA-256 файлов SDK внутри пода с манифестом релиза. Проверь публикацию, повторный вызов по `program_id` и холодный запуск без внешней сети.

На новом узле до монтирования томов выполни `bash deploy/scripts/sandbox-environments.sh "$SDK"` и `bash deploy/scripts/sandbox-runtime.sh "$BIN/sandbox-controller"`. Сверь разные UUID и сокеты containerd Sandbox, Docker и MicroK8s. Выполни `bash deploy/scripts/sandbox-volumes.sh` из контекста кластера. Проверь PVC `sandbox-environments` для чтения и `sandbox-programs` для постоянного хранилища OCI.

На `master` проверь KVM и запас ресурсов Linux/amd64 по [§7 и §9 плана](../../../docs/research/sandbox/implementation.md). Сверь происхождение, лицензии и digest компонентов. Убедись, что платформа хранит исходники, зависимости и все слои программы. Закрой внешний маршрут и публичный DNS. Проверь публикацию из локальных источников и холодный запуск по digest на узле с пустым кэшем после перезапуска. Повтори после уборки и восстановления резервной копии. Зафиксируй архитектуру CPU, фактический runtime, результаты и внешние обращения. Отсутствие обязательного объекта должно завершать операцию явной ошибкой. Без этих доказательств автономность не подтверждена.

## Чек-листы типовых операций

### Изменить платформенный JSON для кластера

1. Общая структура и значения по умолчанию — только в корневом **`conf.json`**.
2. То, что в K8s задаётся через Helm ENV (**`SERVER__*_SERVICE_URL`** и т.д. в **`templates/_helpers.tpl`**) — править **`values.yaml`** (имена сервисов и порты), не дублировать те же URL в **`app-conf.k8s-overlay.json`**.
3. Только то, для чего нет Helm ENV (например состав **`cdp_endpoints`**) — **`deploy/helm/agent-lab/files/app-conf.k8s-overlay.json`**.
4. **`make render-helm-app-conf`** (или **`make k8s-lint`**) после изменения канона или overlay; **`app-conf.json`** не коммитится (`.gitignore`).

### Добавить новый сервис

1. Описать в `values.yaml` под `applications.<name>`: port, replicas, command, resources, serviceName.
2. Если структура отличается от существующих (например, нужен initContainer) — добавить особый случай в `templates/30-apps/deployments.yaml` через `{{- if eq $name "..." }}`.
3. Добавить путь в `templates/80-ingress/platform-ingress.yaml`, если нужен внешний URL.
4. Добавить service name в `EXPECTED_DEPLOYMENTS` в `deploy/scripts/cluster-health.sh`.
5. Локально: `make k8s-template | less` — посмотреть рендер. `make k8s-lint`.
6. PR. После merge — `make k8s-deploy IMAGE_TAG=<sha>`.
7. `make k8s-health`.

### Добавить секрет

1. Новый ключ в Kubernetes Secret `platform-secrets`: правка `templates/01-platform-secrets.yaml` (`stringData`), `_helpers.tpl::agentlab.appEnv` (`secretKeyRef.key`).
2. Новый GitHub Secret в репо.
3. Правка `deploy/scripts/helm_platform_secrets_json.sh` (новый `--arg` и поле в объект jq для `platformSecrets.*`).
4. Секрет должен быть в окружении `make prod` / `make k8s-deploy`: `helm_platform_secrets_json.sh` читает его из ENV.
5. Правка `deploy/README.md` раздел "Платформа" (таблица секретов).
6. PR + deploy. `kubectl describe secret platform-secrets -n platform` — проверить наличие нового ключа.

### Добавить PVC

1. Если для StatefulSet — `volumeClaimTemplates` в `templates/{10-postgres,11-redis,...}/statefulset.yaml`.
2. Если standalone — отдельный `PersistentVolumeClaim` в подходящем templates каталоге.
3. `storageClassName: {{ .Values.storageClassName }}` (microk8s-hostpath).
4. PR + deploy. `kubectl get pvc -n platform` → Bound.

### Voice / speech (STT/TTS/VAD): диагностика

См. также `.cursor/rules/voice.mdc`.

1. Канон выбора провайдера в кластере: ENV `VOICE__STT__/VOICE__TTS__/VOICE__VAD__*`
   (Pydantic `settings.voice.{stt,tts,vad}.*`) — это **только** deployment-default.
   Per-company override живёт в БД таблице `company_voice_providers`, per-call —
   в `SpeechOverride` (request scope). Прямая правка ENV/секрета **не отменяет**
   per-company запись; смотри сначала её.
2. `provider-litserve` (порт 8014) обслуживает `/v1/audio/transcriptions`,
   `/v1/audio/speech`, `/v1/audio/vad` для backend `litserve`. Проверка из
   master:
   ```bash
   POD=$(kubectl get pod -n platform -l app=provider-litserve -o jsonpath='{.items[0].metadata.name}')
   kubectl exec -n platform "$POD" -- wget -qO- http://127.0.0.1:8014/v1/models | head -c 400
   kubectl logs -n platform "$POD" --tail=200
   ```
3. Симптом «нет звука у пользователя» / «ошибка распознавания»:
   - `kubectl logs -n platform deployment/voice --tail=500 | rg 'voice_resolver|stt|tts|vad'`;
   - найти `request_id` в логах → дотащить до Loki / Grafana по сквозному `request_id`.
   - проверить, нет ли в БД per-company override на «битого» провайдера:
     ```bash
     kubectl exec -n platform postgres-0 -- \
       psql -U platform_user -d agent_shared -c \
         "SELECT company_id, kind, provider, model, updated_at FROM company_voice_providers WHERE company_id='<id>';"
     ```
4. Yandex/Sber секреты не подъехали: `kubectl get secret platform-secrets -n platform -o jsonpath='{.data.stt-yandex-api-key}' | base64 -d | head -c 5`
   (если пусто — проверь GitHub Secret `VOICE__STT__YANDEX__API_KEY`,
   `helm_platform_secrets_json.sh`, после `make k8s-secrets-sync` пересоздай
   под voice/flows: `kubectl rollout restart deploy/voice deploy/flows -n platform`).
5. `cluster-health.sh` секция «Provider Litserve (audio)» проверяет наличие
   эндпоинтов и доступность пода — должна быть `[OK]` после деплоя.
6. GPU-ноду рестартили — проверь `kubectl exec deployment/provider-litserve -- nvidia-smi`
   (драйвер) и cold-start модели (логи `gigaam-v3-rnnt-ru` / `silero-tts-v5-5-ru` /
   `silero-vad-v5` загружаются один раз на старт пода).
7. `voice` и `provider-litserve` оба на `master`. GPU-образ тянется из `linnex.cr.cloud.ru` через pre-pull/pull secret.

### Расследование инцидента

1. `make k8s-health` — что упало.
2. Если `service down` алёрт — `kubectl logs -n platform deployment/<svc> --tail=500`.
3. По trace_id из лога — Tempo waterfall (Grafana → Explore → Tempo → search by trace_id).
4. `kubectl describe pod -n platform <pod>` → Events (Failed/OOMKilled/ContainerCannotRun).
   - При `Init` фазе — `kubectl logs <pod> -c db-migrate` (`db_migrate upgrade`, таблица `oxyde_migrations`).
5. `kubectl get events -n platform --sort-by='.lastTimestamp' | tail -50`.
6. Если Helm-релиз сломан — `helm history agent-lab -n platform` → `helm rollback agent-lab <REV>`.
7. Подробные сценарии — [`troubleshooting.md`](mdc:.cursor/skills/devops-engineer/troubleshooting.md).

### Деплой нового образа без CI

```bash
TAG="my-test-$(date +%s)"
docker build --target full -t linnex.cr.cloud.ru/agent-lab:$TAG .
docker push linnex.cr.cloud.ru/agent-lab:$TAG
make k8s-deploy IMAGE_TAG=$TAG
make k8s-health
# Если что-то не так:
make k8s-rollback
```

### Бэкап перед опасной операцией

```bash
make k8s-backup
# Делать ПЕРЕД любой миграцией БД, изменением schema, restore тестового дампа.
```

## Анти-паттерны (что я НЕ делаю)

- НЕ создаю ad-hoc YAML вне Helm-чарта.
- НЕ открываю порты на хосте через `ufw` — связь через ClusterIP.
- НЕ запускаю `docker compose` на проде (compose только для dev/test).
- НЕ коммичу kubeconfig или платформенные секреты **в git**; запись в **GitHub Actions Secrets** через `gh secret set` или UI при наличии доступа — нормальная операция (не в репозиторий).
- НЕ использую `kubectl edit` — только PR + `make k8s-deploy`.
- НЕ вызываю `kubectl apply -f` отдельных манифестов мимо чарта.
- НЕ делаю «разовый» bash-скрипт в чате — оформляю в `deploy/scripts/<имя>.sh` с _common.sh.
- НЕ удаляю PVC при `helm uninstall` — данные остаются, удаляю явно.
- НЕ делаю изменения секретов через `kubectl create secret` руками — только через `make k8s-secrets-sync` или CI.

## Прогрессивные ссылки

- Пошаговые сценарии (первичная настройка, откат, restore, обновление NVIDIA driver, добавление ноды) — [`runbooks.md`](mdc:.cursor/skills/devops-engineer/runbooks.md).
- Справочник кластера (чарт, ingress и приоритеты, Grafana forwardAuth, GPU, observability, деплой) — [`cluster-reference.md`](mdc:.cursor/skills/devops-engineer/cluster-reference.md).
- Каталог типовых проблем и команд диагностики — [`troubleshooting.md`](mdc:.cursor/skills/devops-engineer/troubleshooting.md).
