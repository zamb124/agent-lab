# GitHub Actions

| Workflow | Триггер | Описание |
|---|---|---|
| [`deploy.yml`](deploy.yml) | `workflow_dispatch` | Build → push GHCR → `helm upgrade --install` в MicroK8s; input **`replace_orphan_platform_secret`** |
| [`mobile-android-build.yml`](mobile-android-build.yml) | manual / по тегу | Сборка Android-приложения |
| [`mobile-pwa-lighthouse.yml`](mobile-pwa-lighthouse.yml) | по расписанию / manual | Lighthouse аудит PWA (`PWA_LIGHTHOUSE_URL`) |
| [`desktop-ci.yml`](desktop-ci.yml) | push/PR по путям Linnex Agent | `cargo fmt`, `clippy`, `test` workspace `desktop/` на macOS, Windows и Linux; свежесть клиентского контракта |
| [`desktop-release.yml`](desktop-release.yml) | manual | Установщики Linnex Agent: universal DMG, NSIS x64/arm64, AppImage и deb x64/arm64, `latest.json`; тег `linnex-agent-v<версия>` из `desktop/Cargo.toml` |

## Deploy: схема

```
GitHub Actions (Run workflow)
    │
    ├─ build job
    │     docker build --target full
    │     push → ghcr.io/<owner>/agent-lab:<sha> (+ :latest на default branch)
    │
    └─ deploy job (needs: build)
          KUBECONFIG_B64 → ~/.kube/config
          kubectl create secret platform-secrets (из GitHub Secrets)
          helm upgrade --install agent-lab ./deploy/helm/agent-lab \
              --namespace platform --create-namespace \
              --values values.yaml --values values-prod.yaml \
              --set image.tag=<sha> \
              --wait --timeout 60m
          bash deploy/scripts/cluster-health.sh (CHECK_PUBLIC=1)

MicroK8s
└── master (77.91.94.127)         hostname=master, accelerator=nvidia-gpu
    └── Postgres, Redis, apps, workers, observability, ingress, provider-litserve
```

## Конфигурация и секреты

Полная документация и список GitHub Secrets — в `[deploy/README.md](../../deploy/README.md)`. Здесь — короткая выжимка.

### Доступ к кластеру (обязательно)

| Secret | Источник | Где используется |
|---|---|---|
| `KUBECONFIG_B64` | Repository Actions secret; см. **`deploy/README.md`**. |

### Платформенные секреты (передаются в `platform-secrets`)

`deploy` job шагом "Sync platform-secrets" формирует `kubectl create secret generic platform-secrets ...` из переменных окружения (см. полный список в `deploy/README.md`).

Минимум обязательных:

| Secret | Назначение |
|---|---|
| `POSTGRES_PASSWORD` | Пароль PostgreSQL (общий для всех сервисных БД платформы, см. `migrations/services.json` → `postgres.databases`) |
| `AUTH_JWT_SECRET` | Подпись session JWT |
| `SELECTEL_ACCESS_KEY` / `SELECTEL_SECRET_KEY` | Selectel S3 |
| `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | LiveKit |
| `TURN_SECRET` | coturn static-auth-secret |
| `ONLYOFFICE_JWT_SECRET` | OnlyOffice DocumentServer JWT |
| `GRAFANA_ADMIN_PASSWORD` | пароль admin@grafana |

Опциональные: OAuth (Yandex/Google/GitHub/AmoCRM/Apple), LLM API (BotHub/OpenRouter), Search Serper API, Push (VAPID/APNs/FCM), Т-Банк эквайринг (`TINKOFF_TERMINAL_KEY` / `TINKOFF_TERMINAL_PASSWORD`), STT cloud.ru, HF token для litserve.

## OAuth Callback URLs

Прописать в консолях провайдеров:

| Провайдер | Callback URL |
|---|---|
| Yandex | `https://humanitec.ru/auth/callback/yandex` |
| Google | `https://humanitec.ru/auth/callback/google` |
| GitHub | `https://humanitec.ru/auth/callback/github` |
| Apple (Services ID) | `https://humanitec.ru/auth/callback/apple` |

## Что НЕ делает CI

- **Не настраивает кластер MicroK8s.** Это одноразовая операция, см. `[deploy/cluster-setup.md](../../deploy/cluster-setup.md)`.
- **Не ставит cert-manager / ingress-nginx.** Аддоны MicroK8s, включаются вручную при настройке кластера.
- **Не управляет DNS.** A-записи у регистратора, DNS-01 webhook для wildcard — отдельные шаги.
- **Не делает SSH/SCP** — всё через `kubectl` и `helm` поверх `KUBECONFIG_B64`.
- **Не запускает миграции напрямую** — Helm hook Job `migrations` (post-install/post-upgrade) делает `python -m scripts.db.migrate upgrade` сам.

## Откат

Если деплой прошёл, но что-то сломалось:

```bash
helm history agent-lab -n platform
helm rollback agent-lab <REV> -n platform
```

Если деплой не прошёл (helm timeout или валидация не дала пройти):

- `kubectl get pods -n platform` — найти не-Running
- `kubectl describe pod -n platform <pod>` — причина
- `kubectl logs -n platform deployment/<svc> --tail=200`
- При полной поломке: `helm rollback` на предыдущую успешную ревизию.

## Mobile: Lighthouse CI

Workflow `[mobile-pwa-lighthouse.yml](mobile-pwa-lighthouse.yml)` — по расписанию и вручную; проверяет PWA на URL из секрета **`PWA_LIGHTHOUSE_URL`** (например `https://humanitec.ru/`).
