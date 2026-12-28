# CI workflows

| Workflow | Триггер | Описание |
|---|---|---|
| [`deploy.yml`](deploy.yml) | manual | Намеренно отказывает hosted deploy: продакшен выкатывается командой `make prod` с машины с Docker, kubectl, helm и ключами Cloud.ru |
| [`build-base.yml`](build-base.yml) | push в main по deps/base paths / manual | Сборка `linnex.cr.cloud.ru/agent-lab-base` для `linux/amd64` |
| [`build-base-gpu.yml`](build-base-gpu.yml) | push в main по deps/base GPU paths / manual | Сборка `linnex.cr.cloud.ru/agent-lab-base-gpu` для `linux/amd64` |
| [`build-test-images.yml`](build-test-images.yml) | push в main по a2a paths / manual | GitVerse runner `linnex-mac`: предсборка `linnex.cr.cloud.ru/agent-lab-test-a2a:<hash>` для `make test-up` |
| [`desktop-ci.yml`](desktop-ci.yml) | push/PR по путям Linnex Agent | `cargo fmt`, `clippy`, `test` workspace `desktop/`; свежесть клиентского контракта |
| [`desktop-release.yml`](desktop-release.yml) | manual | Установщики Linnex Agent: universal DMG, NSIS x64/arm64, AppImage и deb x64/arm64, `latest.json` |
| [`desktop-authenticode.yml`](desktop-authenticode.yml) | изменения подписи / manual | Тест подписи и установки NSIS на Windows x64 и ARM64 |
| [`desktop-store.yml`](desktop-store.yml) | изменения упаковки / manual | Сборка и проверка MSIX для Partner Center без публикации |
| [`mail-live.yml`](mail-live.yml) | manual | Opt-in live-проверка почты против ISPmanager/IMAP/SMTP |
| [`mobile-android-build.yml`](mobile-android-build.yml) | manual / по тегу | Сборка Android-приложения |
| [`mobile-pwa-lighthouse.yml`](mobile-pwa-lighthouse.yml) | по расписанию / manual | Lighthouse аудит PWA (`PWA_LIGHTHOUSE_URL`) |

## Продакшен

Канон — не workflow, а локальная идемпотентная команда:

```bash
make prod
```

`deploy/scripts/prod.sh` пушит в `linnex.cr.cloud.ru` только отсутствующие immutable tags первых 7 символов `HEAD`, делает pre-pull на ноде и затем вызывает `make k8s-deploy IMAGE_TAG=<sha>` + `cluster-health.sh`. Нужные ключи — `CLOUD_RU_KEY_ID` / `CLOUD_RU_KEY_SECRET` или macOS keychain `cloudru-linnex`.

## Test-compose image

`make test-up` не требует GitHub CLI/GHCR. `scripts/testing/ensure_compose_images.py` сначала использует локальный exact image, затем пытается pull из `linnex.cr.cloud.ru`, а при miss собирает локально. Workflow `build-test-images.yml` — только accelerator на GitVerse runner `linnex-mac`; offline runner не блокирует разработчика.

## Секреты

Полный список секретов и правил — [`deploy/github-actions-secrets-checklist.md`](../../deploy/github-actions-secrets-checklist.md). Для test-image workflow в GitVerse нужны только `CLOUD_RU_KEY_ID` и `CLOUD_RU_KEY_SECRET`; синхронизация — `bash deploy/scripts/gitverse_sync_ci_secrets.sh`.
