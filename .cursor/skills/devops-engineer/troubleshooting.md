# DevOps Troubleshooting — каталог типовых проблем

Каждая проблема: симптом → команды диагностики → причина → решение.

## 1. Pod в `CrashLoopBackOff` / `Error`

**Команды:**
```bash
kubectl get pods -n platform | grep -v Running
POD=<имя>
kubectl describe pod -n platform $POD | tail -50
kubectl logs -n platform $POD --previous --tail=200
kubectl logs -n platform $POD --tail=200
```

**Типовые причины:**
- ENV не задан → проверить `kubectl get secret platform-secrets -n platform -o yaml | grep <key>`. Решение: `make k8s-secrets-sync`.
- Postgres недоступен → init-контейнер **`wait-postgres`** в `Init:CrashLoopBackOff`. `kubectl logs <pod> -c wait-postgres`. Дальше — секция 4.
- Миграции упали → init-контейнер **`db-migrate`** в `Init:Error`. `kubectl logs <pod> -c db-migrate` показывает stack trace `python -m scripts.db.migrate upgrade`. Параллельный старт ждёт advisory lock и дописывает в `oxyde_migrations` файлы, которых там ещё нет. База, в которой уже есть таблицы и нет записи `0001_initial`, не накатывается: её нужно поднять пустой. После фикса pod сам прогонит `upgrade` при следующем старте.
- OOMKilled → `kubectl describe pod` → Events показывают OOMKilled. Решение: поднять `resources.limits.memory` в `values.yaml`.
- Образ не подгрузился (`ImagePullBackOff`) — см. секцию 2.

## 2. `ImagePullBackOff` / `ErrImagePull` / helm `--wait` > 15 минут

**Команды:**
```bash
kubectl describe pod -n platform $POD | grep -A5 Events
kubectl get pods -n platform -o wide | awk 'NR==1 || /Init|Pending|ContainerCreating/'
ssh root@77.91.94.127 'journalctl -u snap.microk8s.daemon-containerd --since "2 hours ago" | grep PullImage'
```

**Причины:**
- Тэг не существует в Cloud.ru → проверить `docker manifest inspect linnex.cr.cloud.ru/agent-lab:<tag>` и вывод `make prod`.
- Нет access от MicroK8s к `linnex.cr.cloud.ru` → `kubectl get nodes -o wide` (есть ли интернет на ноде), проверить Secret `linnex-cr-pull` и `docker manifest inspect linnex.cr.cloud.ru/agent-lab:<tag>` с ключами Cloud.ru.
- Приватный образ без imagePullSecret → нужен imagePullSecret (для public образа не требуется).
- kubelet image GC при диске ≥85% сносит слои во время pull (`image_gc_manager.go`).

**Решение:**
- Диск: `make k8s-gpu-prune`. `/etc/hosts` содержит `master`.
- Перебилдить с правильным тэгом: `make k8s-deploy IMAGE_TAG=<correct-tag>`.

## 3. Certificate `Issuing` уже > 5 минут

**Команды:**
```bash
kubectl get certificate -n platform
kubectl describe certificate platform-tls -n platform
kubectl get certificaterequests -n platform
kubectl get challenges -A
kubectl describe challenge -n platform <name>
kubectl logs -n cert-manager deployment/cert-manager --tail=200
kubectl logs -n cert-manager deployment/cert-manager-webhook-regru --tail=200
```

**Причины:**
- DNS-01 webhook (`cert-manager-webhook-regru`) не отвечает → `kubectl get pods -n cert-manager`, `kubectl logs -n cert-manager deployment/regru-webhook`.
- IP master-ноды не в whitelist Reg.ru API (Настройки → API в личном кабинете) → webhook возвращает `ACCESS_DENIED_FROM_IP`.
- Reg.ru-credentials Secret неактуален → `kubectl delete secret regru-credentials -n cert-manager` и `bash deploy/scripts/setup-wildcard-tls.sh`.
- Rate limit Let's Encrypt (5 за неделю на один домен) → подождать или использовать staging issuer.
- **Сертификат создан по ingress-аннотации** `cert-manager.io/cluster-issuer: letsencrypt-prod` (HTTP-01) → `Owner: Ingress`, `issuerRef: letsencrypt-prod`, такого ClusterIssuer в кластере нет → бесконечный `Issuing`. Признак: `kubectl describe certificate platform-tls -n platform | grep -E 'Issuer Ref|Owner'` показывает не `letsencrypt-prod-dns01`. `kubectl apply` поверх НЕ переопределяет ownerReferences/issuerRef. Решение: `setup-wildcard-tls.sh` сам убирает аннотацию и удаляет orphan-Certificate (step 5b) — повторный запуск починит.

**Решение:**
- `bash deploy/scripts/setup-wildcard-tls.sh` (идемпотентно — снимает чужие аннотации, убирает orphan-Certificates, пересоздаёт Issuer и Certificate).
- Принудительный перевыпуск: `kubectl delete certificate platform-tls -n platform` → скрипт пересоздаст.

## 4. Postgres под `Pending` / не Running

**Команды:**
```bash
kubectl describe pod postgres-0 -n platform | tail -30
kubectl get pvc -n platform | grep postgres
kubectl describe pvc data-postgres-0 -n platform
kubectl get events -n platform --sort-by='.lastTimestamp' | tail -30
```

**Причины:**
- PVC не Bound → проверить `kubectl get sc` (StorageClass `microk8s-hostpath` есть?).
- nodeSelector `kubernetes.io/hostname: master` не матчится → проверить `kubectl get node` (есть ли нода с таким hostname).
- Диск на ноде кончился → `ssh root@77.91.94.127 df -h /var/snap/microk8s/common/default-storage`.
- init.sql упал → `kubectl logs postgres-0 -n platform`. Часто из-за прав на ConfigMap или дубликата в init.sql.

**Решение:**
- При нехватке места: cleanup накопленных snap revisions: `ssh root@77.91.94.127 'snap set system refresh.retain=2 && snap refresh'`.
- При проблемах с init.sql: правка `deploy/helm/agent-lab/files/postgres-init.sql` + `make k8s-deploy`. Если PVC уже инициализирован старой версией — init.sql НЕ перезапустится. Решение: `kubectl exec postgres-0 -- psql ...` для миграции вручную или пересоздание PVC (с потерей данных — нужен backup).

## 5. Inference не запускается на GPU

### Процесс работает, но Router не публикует модель

Сверь каталог через Router и статус в консоли локальных моделей. При `inference.router.waiting` проверь готовность frontend, контейнер `db-migrate` и доступность PostgreSQL. После восстановления Router дождись автоматического прогрева. При `inference.prepare.failed` сверь этап, тип исключения и поколение. Убедись, что предыдущая работа на GPU завершилась. Таймаут клиента не освобождает устройство.

Для повторного прогрева одной модели в состоянии `failed` с причиной `warmup_failed` передай её публичное имя и поколение из журнала. Первая команда проверяет состояние. Вторая ставит в очередь только это поколение. Дождись ответа 200 от пробы и проверь публикацию.

```bash
kubectl -n platform exec -i deployment/inference -- python - "$MODEL" "$GENERATION" < deploy/scripts/retry_inference_warmup.py
kubectl -n platform exec -i deployment/inference -- python - "$MODEL" "$GENERATION" --apply < deploy/scripts/retry_inference_warmup.py
kubectl -n platform exec -i deployment/inference -- python - < deploy/scripts/check_inference_models.py
```

### Процесс не запускается

**Симптомы:** `nvidia.com/gpu: 0` в Allocatable, под `Pending`, или CrashLoopBackOff с `RuntimeError: cuda not available`.

**Команды:**
```bash
kubectl get pods -n platform -o wide | grep inference
kubectl describe node master | grep -A3 Allocatable
kubectl describe pod -n platform <inference-pod>
kubectl logs -n platform deployment/inference --tail=200
kubectl get pods -n kube-system -l app.kubernetes.io/name=nvidia-device-plugin
kubectl logs -n kube-system daemonset/nvidia-device-plugin-daemonset --tail=200

# На master:
ssh root@77.91.94.127
nvidia-smi
microk8s ctr --address /var/snap/microk8s/common/run/containerd.sock plugins ls | grep cri
```

**Причины:**
- `nvidia-device-plugin-daemonset` (kube-system) не запустился — без него `nvidia.com/gpu` нет в Allocatable.
- Driver сломался после обновления ядра → `nvidia-smi` падает → переустановить driver (см. runbook 7).
- Лейбл `accelerator=nvidia-gpu` не проставлен → `kubectl label node master accelerator=nvidia-gpu --overwrite`.
- Containerd drop-in `99-nvidia.toml` отсутствует или содержит `disabled_plugins` (`cri`) → CRI plugin не загружается, kubelet падает с `Unimplemented runtime.v1.RuntimeService`.

**Решение:**
- `kubectl label node master accelerator=nvidia-gpu --overwrite`
- `bash deploy/scripts/bootstrap-nvidia.sh` (восстановит containerd drop-in и imports в template).
- При полном провале driver: runbook 7.

**nvcr.io 403 (anonymous pull закрыт):** если `nvidia-device-plugin` в `ImagePullBackOff` с `failed to authorize: unexpected status 403` от `nvcr.io` — NVIDIA отключила анонимный pull (`/v2/` ping и token-endpoint тоже 403). Зеркал `k8s-device-plugin:v0.20.x` на Docker Hub/GHCR нет. Обход — собрать образ из исходников и импортировать под тем же именем (`imagePullPolicy: IfNotPresent` подхватит локальный):

```bash
git clone --depth 1 --branch v0.20.1 https://github.com/NVIDIA/k8s-device-plugin /tmp/k8s-dp
# Финальная стадия deployments/container/Dockerfile тоже на nvcr (distroless) —
# заменить FROM на debian:trixie-slim и `ln -s /busybox/sh /bin/sh` → `ln -sf`.
docker buildx build --platform linux/amd64 \
  -f deployments/container/Dockerfile -t nvcr.io/nvidia/k8s-device-plugin:v0.20.1 \
  -o type=oci,dest=/tmp/k8s-device-plugin.tar /tmp/k8s-dp
scp /tmp/k8s-device-plugin.tar root@77.91.94.127:/tmp/
ssh root@77.91.94.127 'microk8s ctr images import /tmp/k8s-device-plugin.tar && \
  kubectl -n kube-system delete pod -l app.kubernetes.io/name=nvidia-device-plugin'
```

## 6. Ingress отдаёт 502 / 503 / 504

**Команды:**
```bash
kubectl get ingress -n platform
kubectl describe ingress platform -n platform
kubectl get endpoints -n platform <service-name>
kubectl get pods -n platform -l app=<service> -o wide
kubectl logs -n platform deployment/<service> --tail=100
# Логи traefik (microk8s ingress addon):
kubectl logs -n ingress daemonset/nginx-ingress-microk8s-controller --tail=200
```

**Причины:**
- Под не Ready → readiness probe не проходит. `kubectl describe pod`.
- Service не имеет endpoints → labels не совпадают между Deployment и Service. `kubectl get endpoints -n platform`.
- Ingress controller не видит правило → `kubectl describe ingress` (`ingressClassName: public`).
- TLS expired → см. секцию 3.

**Решение:**
- Если под не готов: подождать readinessProbe (есть `startupProbe`), или поднять `failureThreshold`.
- Если labels рассинхронизированы: правка template + `make k8s-deploy`.

## 7. Loki не пишет логи / в Explore пусто

**Команды:**
```bash
kubectl get pods -n platform -l app=alloy -o wide   # должен быть на КАЖДОЙ ноде
kubectl logs -n platform daemonset/alloy --tail=200
kubectl get sa -n platform alloy
kubectl get clusterrolebinding alloy -o yaml
kubectl exec -n platform loki-0 -- wget -q -O - http://localhost:3100/ready
```

**Причины:**
- alloy DaemonSet не запущен на новой ноде → проверить `tolerations` в `templates/70-observability/alloy-daemonset.yaml`.
- ServiceAccount alloy без RBAC → `kubectl get clusterrole alloy`. Должны быть pods/list-watch и nodes/proxy.
- alloy не может прочитать `/var/log/pods` → проверить `securityContext` в DaemonSet.
- Loki переполнен → `kubectl exec loki-0 -- df -h /loki`. Решение: правка `files/loki.yaml` (`retention_period`).

## 8. Trace_id есть в логе, но в Tempo не находится

**Команды:**
```bash
kubectl get pods -n platform | grep tempo
kubectl logs -n platform tempo-0 --tail=200
kubectl exec -n platform deployment/alloy -c alloy -- env | grep OTEL
```

**Причины:**
- Сервис не отправляет trace в Alloy → проверить `TRACING__OTLP_ENDPOINT=http://alloy:4317` в Pod env.
- Alloy не форвардит → лог alloy.
- Tempo переполнен → проверить PVC.

## 9. Helm

### 9.1 `invalid ownership metadata` у Secret `platform-secrets`

**Симптомы:** helm upgrade/install падает: нет `app.kubernetes.io/managed-by: Helm` и `meta.helm.sh/release-name` у Secret.

**Причина:** **`platform-secrets`** создан не Helm (kubectl apply / импорт при переезде), а чарт включает **`platformSecrets.create: true`**. Precheck пропускал случай «релиз уже есть».

**Решение:**
- Релиз есть: `make k8s-helm-adopt-orphans ORPHANS="secret/platform-secrets"` (CI precheck делает то же сам).
- Релиза нет: `kubectl delete secret platform-secrets -n platform` или Deploy с **`replace_orphan_platform_secret`**.

Префлайт: **`deploy/scripts/helm_precheck_install_secret_conflict.sh`**.

### 9.2 `helm upgrade` завис / timeout

**Команды:**
```bash
kubectl get events -n platform --sort-by='.lastTimestamp' | tail -50
kubectl get pods -n platform | grep -v Running
helm history agent-lab -n platform   # последняя ревизия pending-upgrade?
```

**Причины:**
- Истёк лимит **`helm --wait`** (**`context deadline exceeded`** в логе Helm) — первый install с большим числом образов и StatefulSets часто дольше 15m; в репозитории по умолчанию **30m** (CI и `HELM_WAIT_TIMEOUT` в Makefile).
- Под не входит в Ready (failed startupProbe) → `helm upgrade --wait` ждёт rolloutReady.
- PVC не Bound (см. секцию 4).
- Ресурсный квоты: `kubectl describe nodes | grep Allocated` — нет ли OOM на ноде.
- Helm в pending state из-за фейла предыдущего: см. **§9.3** или `helm rollback agent-lab -n platform` / при крайней необходимости `helm uninstall && reinstall`.

**Решение:**
- Подкрутить `--timeout 45m` при очень медленном первом pull образов (по умолчанию **30m** в Makefile и CI).
- Если нужно только снять блокировку **без отката приложений** — **§9.3**.
- Если нужен именно откат манифестов предыдущей ревизии: `helm history` → `helm rollback`.

### 9.3 `another operation (install/upgrade/rollback) is in progress`

**Симптомы:** `helm upgrade` / CI Deploy падает с **`UPGRADE FAILED: another operation ... is in progress`**.

**Причина:** предыдущий install/upgrade/rollback оборвался (timeout, Ctrl+C, второй параллельный деплой). В namespace остаётся Helm Secret ревизии с label **`status=pending-upgrade`**, **`pending-install`** или **`pending-rollback`** (`sh.helm.release.v1.<release>.v<N>`).

**Решение без `helm rollback` (Pod в кластере не откатываются):**
```bash
make k8s-helm-clear-pending
# эквивалент:
# HELM_NAMESPACE=platform HELM_RELEASE=agent-lab bash deploy/scripts/helm_clear_pending_release.sh
```
Затем повторить **`make k8s-deploy`** или workflow **Deploy**. Убедитесь, что нет второго одновременного запуска Helm против того же релиза.

**Диагностика:**
```bash
kubectl get secrets -n platform -l owner=helm,name=agent-lab -o custom-columns=NAME:.metadata.name,STATUS:.metadata.labels.status
```

## 10. KUBECONFIG_B64 не валиден

**Симптомы:** CI шаг "Configure kubeconfig" падает с `error: not a valid x509 certificate`.

**Решение:** `microk8s config` указывает на `127.0.0.1` — CI с GitHub runner туда не попадёт. Только публичный IP:

```bash
gh secret set KUBECONFIG_B64 --body "$(bash deploy/scripts/kubeconfig-for-github-actions.sh)"
```

## 11. PVC не расширяется

**Команды:**
```bash
kubectl describe pvc <name> -n platform
kubectl get sc microk8s-hostpath -o yaml | grep allowVolumeExpansion
```

**Причины:**
- StorageClass `microk8s-hostpath` не поддерживает онлайн-расширение → `allowVolumeExpansion: false`.

**Решение:**
- Backup → удалить PVC → пересоздать с большим размером → restore.

## 12. Планировщик не назначает Inference на master

**Команды:**
```bash
kubectl describe pod <pod> -n platform | grep -A5 Events
kubectl describe node master | grep -A3 Labels
kubectl describe node master | grep -A5 Taints
```

**Причины:**
- Лейбл слетел → `kubectl label node master accelerator=nvidia-gpu --overwrite`.
- На master не должно быть taint `dedicated=gpu`.

## 13. Worker Deployment не обрабатывает задачи

**Команды:**
```bash
kubectl get pods -n platform | grep worker
kubectl logs -n platform deployment/flows-worker --tail=200
# Redis broker:
kubectl exec -n platform redis-0 -- redis-cli -n 1 keys 'taskiq:*' | head
kubectl exec -n platform redis-0 -- redis-cli -n 1 llen 'taskiq:queue:default'
```

**Причины:**
- Воркер падает на старте → лог покажет ImportError / неверный AUTH_JWT_SECRET и т.п.
- Очередь пустая → задачи не пишутся (баг на стороне отправителя — см. логи app сервиса).
- Воркеры подключаются к не тому Redis → проверить `TASKS__BROKER_URL`.

## 14. После деплоя `make k8s-health` показывает FAIL для нескольких сервисов

**Команды:**
```bash
make k8s-health 2>&1 | grep FAIL
kubectl get pods -n platform | grep -v Running
kubectl get events -n platform --sort-by='.lastTimestamp' | tail -50
```

**Решение:**
- Если массово (вся платформа): откат — `make k8s-rollback`.
- Если 1-2 сервиса: `kubectl rollout restart deployment/<svc> -n platform`. Если не помогает — `kubectl logs` и анализ.

## 15. Загрузка диска master на 100%

**Команды:**
```bash
ssh root@77.91.94.127
df -h
du -sh /var/snap/microk8s/common/default-storage/* | sort -h | tail
du -sh /var/lib/snapd/* | sort -h | tail
```

**Причины:**
- Loki/Tempo переполнили PVC.
- Накопленные snap revisions.
- Docker images cache (если оставались от docker compose).

**Решение:**
- `snap set system refresh.retain=2 && snap refresh`.
- Уменьшить `retention_period` в `files/loki.yaml`.
- Если на ноде остались docker volumes от compose-стека: `docker volume ls`, `docker volume prune` (ОПАСНО если волюм нужен).

## 16. Sync (WebSocket) не подключается

**Команды:**
```bash
# В браузере DevTools → Network → WS → проверить URL и статус.
kubectl logs -n platform deployment/sync --tail=200
kubectl get ingress platform -n platform -o yaml | grep -A2 sync
```

**Причины:**
- Backend pod не Ready (readiness probe не проходит) → `kubectl describe pod`.
- WebSocket Upgrade проходит автоматически (traefik по умолчанию).
- AUTH_JWT_SECRET рассогласован между фронтом и sync → один Secret, одно значение.

## Полезные общие команды

```bash
# Все события за последний час, отсортированные:
kubectl get events -A --sort-by='.lastTimestamp' | tail -50

# Топ потребителей CPU/RAM:
kubectl top nodes
kubectl top pods -n platform --sort-by=memory

# Что именно изменилось в helm release:
helm get values agent-lab -n platform > /tmp/current.yaml
diff /tmp/current.yaml deploy/helm/agent-lab/values.yaml

# Снятие текущего рендера манифестов из релиза:
helm get manifest agent-lab -n platform > /tmp/release.yaml

# Принудительный rollout без изменений (например после изменения Secret):
kubectl rollout restart deployment -n platform

# Проверить что Pod видит правильный Secret:
kubectl exec -n platform deployment/frontend -- env | grep AUTH

# Прокси Postgres локально (для psql / DBeaver):
kubectl port-forward -n platform postgres-0 5432:5432
# затем: psql -h 127.0.0.1 -U platform_user platform_shared
```
