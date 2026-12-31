# DevOps Runbooks — пошаговые сценарии

Каждая операция — через идемпотентный скрипт из `deploy/scripts/`, чтобы повторный запуск был безопасен.

## 1. Первичная настройка кластера с нуля

См. полный гайд в [`deploy/cluster-setup.md`](mdc:deploy/cluster-setup.md). Краткая выжимка:

```bash
# 1. DNS: setup-brand-dns.sh → 77.91.94.127 (оба apex). Whitelist Reg.ru API = этот IP.

# 2. На BM:
ssh root@77.91.94.127
git clone https://github.com/<owner>/agent-lab.git /root/agent-lab-deploy && cd /root/agent-lab-deploy
bash deploy/scripts/bootstrap-master.sh
# exit 10 — reboot и повторить

# 3. Wildcard TLS (kubectl на новый кластер):
export REGRU_USERNAME=... REGRU_PASSWORD=...
bash deploy/scripts/setup-wildcard-tls.sh

# 4. KUBECONFIG_B64 в GitHub (server 77.91.94.127, не 127.0.0.1; не печатать в чат):
gh secret set KUBECONFIG_B64 --body "$(bash deploy/scripts/kubeconfig-for-github-actions.sh)"

# 5. Заполнить остальные GitHub Secrets (см. deploy/README.md)

# 6. Первый деплой:
make k8s-secrets-sync
make k8s-deploy IMAGE_TAG=<sha>

# 9. Проверка:
make k8s-health
```

## 2. Деплой нового релиза

### Команда

```bash
make prod
```

Берёт текущий коммит. Образа `linnex.cr.cloud.ru/agent-lab:<sha>` или `agent-lab-gpu:<sha>` нет — собирает `linux/amd64` и пушит. Оба тега уже есть — сразу pre-pull и Helm. Postgres пересобирается, когда меняется дерево `deploy/postgres`. Нужны Docker, kubectl, helm и `CLOUD_RU_KEY_ID` / `CLOUD_RU_KEY_SECRET`. Сборка на раннерах GitHub и GitVerse запрещена.

### Вручную (для ad-hoc образов)

```bash
TAG="local-$(date +%s)"
docker build --target full -t linnex.cr.cloud.ru/agent-lab:$TAG .
docker push linnex.cr.cloud.ru/agent-lab:$TAG
make k8s-deploy IMAGE_TAG=$TAG
make k8s-health
```

## 3. Откат деплоя

Если после `make k8s-deploy` cluster-health показывает FAIL:

```bash
helm history agent-lab -n platform
# Найти предыдущую успешную ревизию (REV)
helm rollback agent-lab <REV> -n platform
# или просто на N-1:
make k8s-rollback
make k8s-health
```

Перед откатом проверь совместимость ревизии со схемой. Если ревизия несовместима, сохрани PVC и подготовь исправляющую миграцию. Запрет дампов продакшена → `infrastructure.mdc` § Запреты.

## 4. Диск узла

Для установки и обновления запусти `bash deploy/scripts/node-disk.sh install`. Таймер `linnex-node-disk.timer` срабатывает каждый час. Сверь заполнение общего раздела и результат последнего запуска.

```bash
bash deploy/scripts/node-disk.sh status
bash deploy/scripts/node-disk.sh audit
bash deploy/scripts/node-disk.sh preview
```

## 5. Внеплановая очистка

После проверки плана запусти `bash deploy/scripts/node-disk.sh run`. Повтори проверку состояния и `make k8s-health`. Сохраняй действующие окружения, программы и последний комплект отката Sandbox.

## 6. Перевыпуск/продление TLS-сертификата

cert-manager перевыпускает Let's Encrypt автоматически за 30 дней до истечения. Если что-то сломалось:

```bash
# Посмотреть статус
kubectl get certificate -n platform
kubectl describe certificate platform-tls -n platform
kubectl get certificaterequests -n platform
kubectl get challenges -A

# Принудительный перевыпуск:
kubectl delete certificate platform-tls -n platform
bash deploy/scripts/setup-wildcard-tls.sh   # пересоздаст идемпотентно
# Ждём Ready — скрипт сам поллит до 10 мин

# Логи cert-manager:
kubectl logs -n cert-manager deployment/cert-manager -f
kubectl logs -n cert-manager deployment/cert-manager-webhook-regru -f
```

## 7. Обновление NVIDIA driver

Сними локальные маршруты и дождись освобождения потоков. Проверь состояние PVC и журнал размещений. После обновления проверь каждую ревизию через Router → `inference.mdc` § Инварианты.

```bash
kubectl -n platform scale deployment inference --replicas=0
ssh root@77.91.94.127
cd /root/agent-lab-deploy
git pull
bash deploy/scripts/bootstrap-nvidia.sh
# exit 10 — reboot, затем снова bootstrap-nvidia.sh / bootstrap-master.sh
nvidia-smi
kubectl -n platform scale deployment inference --replicas=1
make k8s-health
```

## 8. Добавление второй ноды (не канон)

Канон — одна нода. Если нужна вторая: `GPU_WORKER_HOST=root@<ip> bash deploy/scripts/join-cluster.sh` и добавить имя в `gpuNodeNames`. Taint `dedicated=gpu` только на **дополнительной** GPU-ноде, не на master.

## 8a. Перенос сервиса на другую ноду

### Apps / Workers / onlyoffice (stateless или с emptyDir — мгновенный)

```bash
# Через CI: GitHub Actions → Deploy → Run workflow
#   apps_node=<node>  или  service_overrides="<svc>=<node>"
# Или вручную:
helm upgrade --install agent-lab ./deploy/helm/agent-lab \
  --namespace platform --reuse-values \
  --set "applications.rag.nodeName=master" \
  --wait --timeout 15m
kubectl get pods -n platform -o wide   # проверить ноду
```

### StatefulSets с PVC

Для PostgreSQL и Redis сохраняй рабочие тома. Перенос логов и метрик на другую ноду выполняй через `deploy/scripts/migrate-pvc.sh` с указанием компонента и целевой ноды. Проверь доступность данных и состояние кластера.

### hostNetwork-сервисы (livekit / coturn / onlyoffice)

ВНИМАНИЕ: смена ноды меняет внешний IP — нужно обновить DNS.

```bash
# Обновляет DNS через Reg.ru API, затем helm upgrade:
REGRU_USERNAME=... REGRU_PASSWORD=... \
bash deploy/scripts/rebind-public-node.sh master 77.91.94.127
# Ждёт DNS_TTL=300s, после чего helm upgrade и cluster-health.sh.
```

## 9. Задания по расписанию

Проверь задания кластера командой `kubectl get cronjobs -A`. Состав сверяй с Helm-чартом и запретами → `infrastructure.mdc` § Запреты.

## 10. Изменение размера PVC

Сверь `kubectl describe pvc data-postgres-0 -n platform`, класс хранилища и свободное место на разделе узла. Для hostpath увеличение заявки не добавляет дискового пространства. При исчерпании ёмкости расширяй файловую систему узла с сохранением данных.

## 11. Пересборка кластера

Зафиксируй соответствие PVC и физических каталогов. До смены конфигурации проверь план подключения существующих данных. Не удаляй PVC и каталоги с данными.

## 12. Breaking change в Kubernetes версии

MicroK8s обновляется через snap channel. Перед обновлением:

```bash
# 1. На master: проверить что всё в одной версии
microk8s kubectl version --short
# Server == Client

# 2. Drain noдev (kubectl drain не работает в MicroK8s так же — лучше snap refresh с маленьким channel-bump)
ssh root@77.91.94.127 'snap refresh microk8s --channel=1.35/stable'
make k8s-health
ssh root@77.91.94.127 'snap revert microk8s'
```

## 13. Изменение OAuth провайдера / секрета

```bash
# 1. Обновить GitHub Secret в Settings.

# 2. Запустить деплой через Actions (или вручную):
make k8s-secrets-sync
# secret platform-secrets обновится

# 3. Перезапустить поды, чтобы они подтянули новый ENV:
kubectl rollout restart deployment -n platform
make k8s-health
```

## 14. Открыть Grafana локально без публичного URL

```bash
kubectl port-forward -n platform svc/grafana 3000:3000
# Открыть http://localhost:3000, логин admin / пароль из Secret platform-secrets.grafana-admin-password
```
