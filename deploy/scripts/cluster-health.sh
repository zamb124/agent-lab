#!/usr/bin/env bash
# Полная проверка здоровья платформы Linnex.
# Запускать локально (с настроенным kubectl) или с master ноды.
#
# Возвращает exit 0 только если ВСЕ проверки прошли. Иначе exit 1 и список упавших.
#
# Запускается:
#   - из CI после `helm upgrade` (шаг "Verify rollout" в .github/workflows/deploy.yml);
#   - вручную: `bash deploy/scripts/cluster-health.sh` или `make k8s-health`.
#
# ENV:
#   PLATFORM_NS=platform                — namespace с подами платформы
#   APEX_HOST=linnex.io              — legacy single apex (если PLATFORM_APEX_HOSTS пуст)
#   PLATFORM_APEX_HOSTS="linnex.io" — все brand apex для public checks
#   GRAFANA_HOST=grafana.linnex.io   — Grafana (PUBLIC)
#   ONLYOFFICE_HOST=onlyoffice.linnex.io
#   LIVEKIT_HOST=livekit.linnex.io
#   CHECK_PUBLIC=1                      — проверить https://… через curl (требует DNS); 0 = только in-cluster
#   PLATFORM_PUBLIC_IP=77.91.94.127     — ожидаемый A-record для apex/subdomain brand DNS (CHECK_PUBLIC=1)

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"

if ! command -v kubectl >/dev/null 2>&1 && ! command -v microk8s >/dev/null 2>&1; then
  log_error "Нужен kubectl или microk8s"
  exit 1
fi

K="$KUBECTL"
APEX_HOST="${APEX_HOST:-linnex.io}"
PLATFORM_APEX_HOSTS="${PLATFORM_APEX_HOSTS:-$APEX_HOST}"
GRAFANA_HOST="${GRAFANA_HOST:-grafana.linnex.io}"
ONLYOFFICE_HOST="${ONLYOFFICE_HOST:-onlyoffice.linnex.io}"
LIVEKIT_HOST="${LIVEKIT_HOST:-livekit.linnex.io}"
CHECK_PUBLIC="${CHECK_PUBLIC:-1}"
PLATFORM_PUBLIC_IP="${PLATFORM_PUBLIC_IP:-77.91.94.127}"

if [ "$CHECK_PUBLIC" = "1" ]; then
  if ! command -v curl >/dev/null 2>&1; then
    log_error "CHECK_PUBLIC=1 требует curl в PATH"
    exit 1
  fi
  if ! command -v dig >/dev/null 2>&1; then
    log_error "CHECK_PUBLIC=1 требует dig в PATH (проверка brand DNS)"
    exit 1
  fi
fi

# Список ожидаемых деплойментов (дефолтный состав под Helm values.yaml + values-prod.yaml).
# При отключении компонента через Helm (*.enabled: false) уберите имя отсюда (см. deploy/README.md
# «Состав приложений: Helm и cluster-health»).
EXPECTED_DEPLOYMENTS=(
  flows frontend networkle rag sync worktracker office wiki sandbox realtime scheduler-api voice browser chromium-cdp search secrets shop geo
  flows-worker scheduler rag-worker sync-worker networkle-worker networkle-summary-worker idle-worker search-worker shop-worker geo-worker
  livekit livekit-egress onlyoffice grafana openfga centrifugo
  prometheus kube-state-metrics
)
EXPECTED_STATEFULSETS=(postgres redis redis-realtime loki tempo seaweedfs)
EXPECTED_DAEMONSETS=(coturn alloy node-exporter)

log_section "Cluster Health Check"

# 1. Ноды Ready
log_section "1) Ноды кластера"
if ! NODES=$($K get nodes -o wide --no-headers) || [ -z "$NODES" ]; then
  log_error "Kubernetes API не вернул список нод"
elif NOT_READY=$(awk '$2 != "Ready" {print $1}' <<<"$NODES") && [ -n "$NOT_READY" ]; then
  log_error "не Ready: $NOT_READY"
else
  log_ok "все ноды Ready"
  sed 's/^/    /' <<<"$NODES"
fi

# 2. GPU на ноде Inference
log_section "2) GPU"
# The stable Service lists the expected deployments, even when a reader is missing.
ROUTER_EXECUTOR=router
if ! ROUTER_READERS=$($K get svc router -n "$PLATFORM_NS" -o 'jsonpath={.metadata.annotations.linnex\.io/router-readers}'); then
  log_error "Не удалось получить состав Router"
fi
read -r -a READERS <<<"${ROUTER_READERS:-router}"
for READER in "${READERS[@]}"; do
  case "$READER" in
    router|router-applications|router-turns|router-local) EXPECTED_DEPLOYMENTS+=("$READER") ;;
    *) log_error "Неизвестный компонент Router" ;;
  esac
done
if [[ " ${READERS[*]} " != *" router "* ]]; then
  if [[ " ${READERS[*]} " == *" router-local "* ]]; then
    ROUTER_EXECUTOR=router-local
  else
    ROUTER_EXECUTOR=router-turns
  fi
fi
if ! INFERENCE_URL=$($K get deploy "$ROUTER_EXECUTOR" -n "$PLATFORM_NS" \
  -o jsonpath='{.spec.template.spec.containers[?(@.name=="router")].env[?(@.name=="ROUTER_INFERENCE_URL")].value}'); then
  log_error "Не удалось прочитать конфигурацию Router"
elif [ -z "$INFERENCE_URL" ]; then
  log_info "Локальные модели отключены в Router"
else
  EXPECTED_DEPLOYMENTS+=(inference)
  if ! INFERENCE_CONFIG=$($K get deploy inference -n "$PLATFORM_NS" \
    -o jsonpath='{.spec.template.spec.containers[?(@.name=="inference")].env[?(@.name=="INFERENCE__INFRA__ACCELERATOR")].value}{" "}{.spec.template.spec.nodeSelector.kubernetes\.io/hostname}'); then
    log_error "Не удалось прочитать конфигурацию Inference"
  else
    read -r ACCELERATOR INFERENCE_HOST <<<"$INFERENCE_CONFIG"
    case "$ACCELERATOR" in
      cpu) log_info "Inference использует CPU" ;;
      cuda)
        if [ -n "$INFERENCE_HOST" ]; then
          check_step \
            "node $INFERENCE_HOST имеет nvidia.com/gpu в Allocatable" \
            "$K get node $INFERENCE_HOST -o jsonpath='{.status.allocatable.nvidia\\.com/gpu}' | grep -qE '^[1-9]'"
        else
          log_error "Для Inference с CUDA не задана нода"
        fi
        ;;
      *) log_error "Неизвестный ускоритель Inference" ;;
    esac
  fi
fi

# 3. Поды Running / Completed / Terminating (старое поколение при rollout — не сбой)
# Терминальные поды Job (phase Failed/Succeeded) — осадок уже завершённых джоб (cron-расписания
# вроде seo-report/mobile-stores), а не нагрузка, которая должна быть Running; backoff живой
# джобы имеет phase Running/Pending и по-прежнему ловится этой проверкой.
log_section "3) Поды в namespace $PLATFORM_NS"
JOB_TERMINAL=$($K get pods -n "$PLATFORM_NS" \
  -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.metadata.ownerReferences[0].kind}{" "}{.status.phase}{"\n"}{end}' 2>/dev/null \
  | awk '$2 == "Job" && ($3 == "Failed" || $3 == "Succeeded") {print $1}' | tr '\n' ' ')
if ! NOT_OK=$($K get pods -n "$PLATFORM_NS" --no-headers \
  | awk -v excl="$JOB_TERMINAL" 'BEGIN { n = split(excl, a, " "); for (i = 1; i <= n; i++) dead[a[i]] = 1 }
    $3 != "Running" && $3 != "Completed" && $3 != "Terminating" && !($1 in dead) {print $1, $3}'); then
  log_error "Kubernetes API не вернул список pods"
elif [ -z "$NOT_OK" ]; then
  log_ok "все поды Running/Completed или Terminating (drain после rollout)"
else
  log_error "не Running:"
  printf '%s\n' "$NOT_OK" | sed 's/^/    /'
fi

# Один снимок на тип нагрузки. Таймаут API не означает ноль реплик.
check_replicas() {
  local kind="$1" ready_field="$2" desired_field="$3"
  shift 3
  local rows name ready desired
  if ! rows=$($K get "$kind" -n "$PLATFORM_NS" --no-headers \
      -o "custom-columns=NAME:.metadata.name,READY:$ready_field,DESIRED:$desired_field"); then
    log_error "Kubernetes API не вернул список $kind"
    return 1
  fi
  for name in "$@"; do
    read -r ready desired <<<"$(awk -v name="$name" '$1 == name {print $2, $3}' <<<"$rows")"
    if [[ "$ready" =~ ^[1-9][0-9]*$ && "$ready" == "$desired" ]]; then
      log_ok "$name ($ready/$desired ready)"
    elif [[ -z "$desired" ]]; then
      log_error "$kind/$name отсутствует"
    else
      log_error "$kind/$name: ready=$ready desired=$desired"
    fi
  done
}

log_section "4) Ожидаемые Deployments"
check_replicas deployment .status.availableReplicas .spec.replicas "${EXPECTED_DEPLOYMENTS[@]}"

log_section "5) StatefulSets"
check_replicas statefulset .status.readyReplicas .spec.replicas "${EXPECTED_STATEFULSETS[@]}"

log_section "6) DaemonSets"
check_replicas daemonset .status.numberReady .status.desiredNumberScheduled "${EXPECTED_DAEMONSETS[@]}"

# 7. PVC bound
log_section "7) PVC"
if ! NOT_BOUND=$($K get pvc -n "$PLATFORM_NS" --no-headers \
  | awk '$2 != "Bound" {print $1, $2}'); then
  log_error "Kubernetes API не вернул список pvc"
elif [ -z "$NOT_BOUND" ]; then
  log_ok "все PVC Bound"
else
  log_error "не Bound:"
  printf '%s\n' "$NOT_BOUND" | sed 's/^/    /'
fi

POSTGRES_PVC_USE=$($K exec -n "$PLATFORM_NS" postgres-0 -- \
  df -P /var/lib/postgresql/data 2>/dev/null | awk 'NR==2 {gsub(/%/, "", $5); print $5}')
if ! printf '%s' "$POSTGRES_PVC_USE" | grep -Eq '^[0-9]+$'; then
  log_warn "не удалось прочитать заполнение PVC postgres"
elif [ "$POSTGRES_PVC_USE" -ge 90 ]; then
  log_error "PVC postgres заполнен на ${POSTGRES_PVC_USE}% (>= 90)"
elif [ "$POSTGRES_PVC_USE" -ge 70 ]; then
  log_warn "PVC postgres заполнен на ${POSTGRES_PVC_USE}% (>= 70)"
else
  log_ok "PVC postgres заполнен на ${POSTGRES_PVC_USE}%"
fi

# 8. Ingress address
log_section "8) Ingress"
if ! INGRESS_LIST=$($K get ingress -n "$PLATFORM_NS" --no-headers \
  -o custom-columns='NAME:.metadata.name,HOST:.spec.rules[*].host,ADDRESS:.status.loadBalancer.ingress[*].ip'); then
  log_error "Kubernetes API не вернул список Ingress"
elif [ -n "$INGRESS_LIST" ]; then
  log_ok "Ingress объекты есть"
  printf '%s\n' "$INGRESS_LIST" | sed 's/^/    /'
else
  log_error "Ingress объектов нет"
fi
# Монолитный Ingress platform (до split на platform-services/frontend) не содержит /worktracker:
# Traefik матчит /worktracker на catch-all frontend → WS 403 (health видит как fail, не 401/101).
if $K get ingress platform -n "$PLATFORM_NS" >/dev/null 2>&1 \
  && $K get ingress platform-services -n "$PLATFORM_NS" >/dev/null 2>&1; then
  check_step \
    "нет устаревшего Ingress platform (удалить: kubectl delete ingress platform -n $PLATFORM_NS)" \
    "false"
fi

# 9. TLS сертификаты cert-manager
log_section "9) Certificates"
if ! CERTIFICATES=$($K get certificate -n "$PLATFORM_NS" --no-headers \
  -o custom-columns='NAME:.metadata.name,READY:.status.conditions[?(@.type=="Ready")].status,NOT-AFTER:.status.notAfter'); then
  log_error "Kubernetes API не вернул список Certificate"
elif [ -z "$CERTIFICATES" ]; then
  log_warn "В $PLATFORM_NS нет Certificate"
elif CERT_NOT_READY=$(awk '$2 != "True" {print $1, $2}' <<<"$CERTIFICATES") && [ -n "$CERT_NOT_READY" ]; then
  log_error "не Ready:"
  printf '%s\n' "$CERT_NOT_READY" | sed 's/^/    /'
else
  log_ok "все Certificate Ready"
  printf '%s\n' "$CERTIFICATES" | sed 's/^/    /'
fi

# 10. Postgres alive
log_section "10) Postgres"
check_step_with_output \
  "pg_isready на postgres-0" \
  "$K exec -n $PLATFORM_NS postgres-0 -- pg_isready -U platform_user -d postgres"

# 11. Redis alive
log_section "11) Redis"
check_step_with_output \
  "redis-cli ping на redis-0" \
  "$K exec -n $PLATFORM_NS redis-0 -- redis-cli ping"

# 12. Loki / Tempo readiness
log_section "12) Loki / Tempo"
check_step \
  "Loki ready" \
  "[ \"$($K get pod loki-0 -n "$PLATFORM_NS" -o jsonpath='{.status.containerStatuses[0].ready}' 2>/dev/null)\" = 'true' ]"
check_step \
  "Tempo ready" \
  "[ \"$($K get pod tempo-0 -n "$PLATFORM_NS" -o jsonpath='{.status.containerStatuses[0].ready}' 2>/dev/null)\" = 'true' ]"

# 12b. TLS Certificate SAN покрывает все brand apex (in-cluster, без curl)
log_section "12b) platform-tls Certificate dnsNames"
CURRENT_CERT_DNS=$($K get certificate platform-tls -n "$PLATFORM_NS" \
  -o jsonpath='{.spec.dnsNames[*]}' 2>/dev/null || true)
for apex in $PLATFORM_APEX_HOSTS; do
  for dns_name in "$apex" "*.$apex"; do
    if [[ " $CURRENT_CERT_DNS " == *" $dns_name "* ]]; then
      log_ok "Certificate platform-tls dnsNames содержит $dns_name"
    else
      log_error "Certificate platform-tls dnsNames не содержит $dns_name"
    fi
  done
done

# 12c. Brand apex DNS указывает на кластер (CHECK_PUBLIC=1)
if [ "$CHECK_PUBLIC" = "1" ]; then
  log_section "12c) Brand apex DNS → ${PLATFORM_PUBLIC_IP}"
  for apex in $PLATFORM_APEX_HOSTS; do
    check_step \
      "dig ${apex} A → ${PLATFORM_PUBLIC_IP}" \
      "[ \"\$(dig +short ${apex} A | head -1)\" = '${PLATFORM_PUBLIC_IP}' ]"
    check_step \
      "dig www.${apex} A → ${PLATFORM_PUBLIC_IP}" \
      "[ \"\$(dig +short www.${apex} A | head -1)\" = '${PLATFORM_PUBLIC_IP}' ]"
  done
fi

# 13. Health-endpoints через ingress (если есть DNS)
if [ "$CHECK_PUBLIC" = "1" ]; then
  log_section "13) Public health endpoints (через Ingress)"
  for apex in $PLATFORM_APEX_HOSTS; do
    for path in "/flows/health" "/networkle/health" "/sync/health" "/worktracker/health" "/secrets/health" "/wiki/health"; do
      check_step \
        "https://${apex}${path}" \
        "curl -fsS --max-time 10 https://${apex}${path} >/dev/null"
    done
    check_step \
      "https://grafana.${apex}/api/health" \
      "curl -fsS --max-time 10 https://grafana.${apex}/api/health >/dev/null"
  done
fi

# 14. User WebSocket — Centrifugo /realtime (не Granian сервисов)
if [ "$CHECK_PUBLIC" = "1" ]; then
  log_section "14) WebSocket upgrade Centrifugo /realtime"
  for apex in $PLATFORM_APEX_HOSTS; do
    check_step \
      "WS upgrade https://${apex}/realtime/connection/websocket (401 или 101, не 500)" \
      "code=\$(curl -sS --http1.1 -o /dev/null -w '%{http_code}' --max-time 10 -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' 'https://${apex}/realtime/connection/websocket'); [ \"\$code\" = '401' ] || [ \"\$code\" = '101' ]"
    check_step \
      "Centrifugo /realtime/health" \
      "curl -fsS --max-time 10 https://${apex}/realtime/health >/dev/null"
    check_step \
      "realtime bus /realtime/api (401 или 404, не 500)" \
      "code=\$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 'https://${apex}/realtime/api/v1/events/missing'); [ \"\$code\" = '401' ] || [ \"\$code\" = '404' ] || [ \"\$code\" = '403' ]"
  done
fi

# 15. Запрет serversscheme h2c на app Service (ломает WS upgrade)
log_section "15) Traefik backend-hop (no h2c on app Service)"
check_step \
  "нет Service с traefik serversscheme=h2c в $PLATFORM_NS" \
  "! $K get svc -n $PLATFORM_NS -o jsonpath='{range .items[*]}{.metadata.annotations.traefik\\.ingress\\.kubernetes\\.io/service\\.serversscheme}{\"\\n\"}{end}' 2>/dev/null | grep -q '^h2c$'"

running_pods() {
  local pods
  pods=$($K get pods -n "$PLATFORM_NS" -l "app=$1" --field-selector=status.phase=Running \
    -o go-template='{{range .items}}{{if not .metadata.deletionTimestamp}}{{.metadata.name}}{{"\n"}}{{end}}{{end}}') || return 1
  [[ -n "$pods" ]] || return 1
  printf '%s\n' "$pods"
}

check_container() {
  local pod=$1 name=$2 limit=$3 status ready restarts reason
  if ! status=$($K get pod "$pod" -n "$PLATFORM_NS" \
      -o jsonpath="{range .status.containerStatuses[?(@.name=='$name')]}{.ready}{' '}{.restartCount}{' '}{.lastState.terminated.reason}{end}"); then
    log_error "$pod/$name не удалось получить состояние"
    return
  fi
  read -r ready restarts reason <<<"$status"
  if [[ $ready != true || ! $restarts =~ ^[0-9]+$ ]]; then
    log_error "$pod/$name не готов или отсутствует"
  elif (( restarts > limit )); then
    log_error "$pod/$name рестартов $restarts (> $limit)"
  else
    log_ok "$pod/$name готов, рестартов $restarts (<= $limit)"
  fi
  case $reason in
    OOMKilled) log_error "$pod/$name lastState OOMKilled" ;;
    ?*) log_warn "$pod/$name lastState $reason" ;;
  esac
}

log_section "16) Inference process"
if [ -z "$INFERENCE_URL" ]; then
  log_info "Проверка процесса Inference отключена вместе с локальными моделями"
elif ! INFERENCE_PODS=$(running_pods inference); then
  log_error "Нет доступных подов inference"
else
  for INFERENCE_POD in $INFERENCE_PODS; do
    check_step_with_output \
      "inference process health" \
      "$K exec -n $PLATFORM_NS $INFERENCE_POD -- curl -fsS --max-time 15 http://127.0.0.1:8014/health >/dev/null"
  done
  # The catalog is shared. Only a client with the execution signing key can
  # request discovery. Inference has a separate, warm-up-only identity.
  check_step_with_output \
    "inference enabled models and capabilities published by Router" \
    "$K exec -i -n $PLATFORM_NS deploy/frontend -c frontend -- python - < '$SCRIPT_DIR/check_inference_models.py'"
fi

# 17. Platform brand API (multi-apex)
if [ "$CHECK_PUBLIC" = "1" ]; then
  log_section "17) Platform brand API (multi-apex)"
  for apex in $PLATFORM_APEX_HOSTS; do
    check_step \
      "https://${apex}/frontend/api/platform/brand base_domain=${apex}" \
      "curl -fsS --max-time 10 https://${apex}/frontend/api/platform/brand | python3 -c \"import json,sys; b=json.load(sys.stdin); assert b.get('base_domain')=='${apex}', b\""
  done
fi

# 18. Browser and isolated Chromium
log_section "18) Browser runtime (CDP + рестарты)"
if ! CHROMIUM_PODS=$(running_pods chromium-cdp); then
  log_error "Нет доступных подов chromium-cdp"
else
  for CHROMIUM_POD in $CHROMIUM_PODS; do
    check_container "$CHROMIUM_POD" chromium-cdp 5
  done
fi
check_step "chromium-cdp network isolation" "$K get networkpolicy chromium-cdp -n $PLATFORM_NS >/dev/null"
if ! BROWSER_PODS=$(running_pods browser); then
  log_error "Нет доступных подов browser"
else
  for BROWSER_POD in $BROWSER_PODS; do
    check_step_with_output \
      "browser app GET /browser/api/v1/health/cdp (in-cluster)" \
      "$K exec -n $PLATFORM_NS $BROWSER_POD -c browser -- \
        curl -fsS --max-time 15 http://127.0.0.1:8009/browser/api/v1/health/cdp >/dev/null"
    check_container "$BROWSER_POD" browser 5
  done
fi

log_section "19) Sandbox (готовность / рестарты / SDK)"
if $K rollout status deployment/sandbox -n "$PLATFORM_NS" --timeout=15s; then
  log_ok "sandbox готов"
else
  log_error "sandbox не готов"
fi
if ! SANDBOX_PODS=$(running_pods sandbox); then
  log_error "Нет доступных подов sandbox"
else
  for SANDBOX_POD in $SANDBOX_PODS; do
    check_container "$SANDBOX_POD" sandbox 3
    check_step_with_output \
      "sandbox GET :8029/health (in-cluster)" \
      "$K exec -n $PLATFORM_NS $SANDBOX_POD -- \
        curl -fsS --max-time 15 http://127.0.0.1:8029/health >/dev/null"
    if $K exec -i -n "$PLATFORM_NS" "$SANDBOX_POD" -c sandbox -- \
        sh -ec 'cd "${SANDBOX_EXEC__ENVIRONMENTS_DIR:?}" && sha256sum --strict --quiet --check -' \
        < "$SCRIPT_DIR/../sandbox/environments-amd64.sha256"; then
      log_ok "Sandbox SDK совпадает с манифестом релиза"
    else
      log_error "не подтверждены контрольные суммы SDK в поде Sandbox"
    fi
  done
fi

log_section "20) TaskIQ workers (рестарты / OOM / death-loop)"
for app in idle-worker search-worker; do
  if ! pods=$(running_pods "$app"); then
    log_error "Нет доступных подов $app"
    continue
  fi
  for pod in $pods; do
    check_container "$pod" worker 3
    [[ $app == search-worker ]] || continue
    if ! logs=$($K logs -n "$PLATFORM_NS" "$pod" --since=5m --tail=200); then
      log_error "$pod не удалось получить логи"
    elif [[ $logs == *'worker-0 is dead'* ]]; then
      log_error "$pod TaskIQ worker-0 is dead за последние 5 мин"
    elif [[ $logs == *'enqueue: вне request-скоупа'* ]]; then
      log_error "$pod enqueue без background_kind на startup"
    else
      log_ok "$pod нет death-loop в логах за 5 мин"
    fi
  done
done

# Итог
print_summary
