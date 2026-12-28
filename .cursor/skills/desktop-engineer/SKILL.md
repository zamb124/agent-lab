---
name: desktop-engineer
description: "Сборка, локальный запуск, e2e и релиз Linnex Desktop: Cargo workspace desktop/, сайдкар IDE-агента, подпись macOS и Windows, MSIX, автообновления, установщики. Использовать при правке desktop/**, desktop-ci, desktop-release, подписи, нотаризации и тестах окна."
---

# Desktop Engineer

При работе с платформой → `main.mdc` § Единый контракт действия.

Выпуск плагинов и проверка каталогов после `make prod` → [agent-distribution](../agent-distribution/SKILL.md).

При работе со временем → `database.mdc` § Время и часовые пояса. Сверь момент между API, локальным хранилищем и UI при смене системной зоны.

Процедуры Linnex Desktop. Публичное имя продукта — Linnex Desktop; crate, сайдкар и release tag используют техническое `linnex-agent`. Нормы — в `.cursor/rules/desktop.mdc`; скил их не пересказывает.

## Локально

Из корня репозитория. Сайдкар и бандл окна собираются до компиляции `src-tauri`.

- `make desktop-dev` — окно с hot-reload.
- `make desktop-lint` — `cargo fmt --check` и `cargo clippy --workspace --all-targets -D warnings`.
- `make test ONLY=desktop-rust` — все цели Cargo, doctest и регистрация в изолированном профиле. Нужны Codex, Claude Code, OpenCode и Copilot в `PATH`.
- `make desktop-build` — релизный установщик текущей ОС. Подпись обновлений читает `TAURI_SIGNING_PRIVATE_KEY`; ключ лежит в `~/.tauri/linnex-agent-updater.key` и в git не входит.
- `npm run build:desktop-ui` — только бандл окна в `desktop/ui-dist`.
- `uv run python -m scripts.build.wire_types --client` — перегенерация контракта после правки моделей платформы; `--check` сверяет без записи.
- `uv run python -m scripts.build.desktop_sidecar` — сайдкар `linnex-agent` под хост.

Тулчейн — `desktop/rust-toolchain.toml`. `cargo` запускается из `desktop/`, не из `src-tauri`.

## Прокси

На dev-машине `HTTP_PROXY` уводит `reqwest` на удалённый прокси, включая `127.0.0.1`. Продуктовый клиент прокси уважает. Тест ядра и e2e-драйвер обнуляют `HTTP_PROXY`/`HTTPS_PROXY` и ставят `NO_PROXY`.

## e2e окна

На целевой ОС запиши версию движка и пройди меню, сочетание в редакторе, zoom, resize и системный выбор папки. Отмени, верни фокус, повтори при отказе в доступе и переподключись. Сверь число команд. Приложи запись реального окна отдельно от результата с моком → `desktop.mdc` § UI.

`make test-up`, затем `uv run pytest tests/ui/desktop -q`. Мок `window.__TAURI__` ходит в пример `desktop/crates/linnex-core/examples/core_stdio.rs`: вход, файлы и подтверждения исполняет ядро. Пример собирается самим тестом.

## Релиз

Workflow `.github/workflows/desktop-release.yml`, запуск вручную. Версия — `[workspace.package] version` в `desktop/Cargo.toml`; тег `linnex-agent-v<версия>` создаёт workflow, занятый тег роняет сборку. Релиз остаётся черновиком, пока smoke на macOS, Windows и Linux не прошёл. GitHub Release хранит internal staging artifacts; публичная раздача идёт через backend proxy.

После smoke job `mirror` скачивает draft assets, запускает `uv run python -m scripts.build.desktop_release_mirror`, кладёт immutable artifacts в `desktop-releases/versions/<version>/`, переписывает updater URLs в `latest.json` на versioned proxy URLs и публикует `desktop-releases/latest/`. До первого релиза backend с `apps/frontend/api/public_desktop_downloads.py` уже развёрнут, иначе проверка публичного URL падает.

Object storage платформы — ClusterIP SeaweedFS, наружу не выставлен. Mirror job поднимает временный `kubectl port-forward` через `deploy/scripts/desktop_release_mirror_cluster.sh` и использует уже существующие deployment secrets `KUBECONFIG_B64`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`; отдельные `DESKTOP_RELEASE_S3_*` secrets в GitHub не нужны.

Без этих значений job падает до скачивания artifacts. Публичный base URL mirror — `https://linnex.io/api/public/desktop/releases`; он задан в workflow и не является секретом.

Секреты репозитория, без них job падает:

- `TAURI_SIGNING_PRIVATE_KEY` и `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` — подпись `latest.json`; лежат в GitHub Environment `desktop-release`, потому что лимит repository secrets уже исчерпан.
- `MACOS_CERTIFICATE_P12`, `MACOS_CERTIFICATE_PASSWORD` — Developer ID Application.
- `APPLE_ID`, `APPLE_ID_PASSWORD`, `APPLE_TEAM_ID` — нотаризация.

### Windows с сайта

1. Для `desktop-release.yml` используй одноразовую Windows-машину с Windows SDK и доступом к ключу через KSP или CSP. Сертификат Code Signing с доверенной цепочкой должен быть доступен в `Cert:\CurrentUser\My`. Закрытый ключ остаётся на защищённом устройстве. Проверь поддержку пакетной подписи провайдером.
2. Выдавай доступ к подписанию только проверенному запуску `desktop-release.yml` из `main` с защитой окружения `desktop-release`. Метка раннера сама по себе не защищает ключ. Не подключай машину с постоянным доступом к ключу к публичному репозиторию. Исключи доступ из PR и любых других задач.
3. На уровне репозитория в Actions → Variables задай одновременно `WINDOWS_SIGNING_RUNNER` (метка защищённого Windows x64 раннера), `WINDOWS_CERTIFICATE_THUMBPRINT` (40 шестнадцатеричных цифр без пробелов) и `WINDOWS_TIMESTAMP_URL` (публичный адрес RFC 3161 от провайдера без секретов).
4. Проверь `desktop-authenticode.yml` на одноразовых GitHub-hosted раннерах. Он создаёт временную цепочку доверия и тестовые EXE. Запусти обычный релиз новой версии. Сверь результаты проверки установщика, окна, IDE-агента и деинсталлятора на чистых x64 и ARM64 до зеркалирования. Для исключения до подключения сертификата см. → desktop.mdc § Исключения.

### Microsoft Store

1. Проверь доступность регистрации компании в Partner Center, верификацию издателя и резервирование имени продукта. Из Product identity перенеси `Package/Identity/Name`, `Package/Identity/Publisher` и `Package/Properties/PublisherDisplayName` в переменные репозитория `WINDOWS_STORE_NAME`, `WINDOWS_STORE_PUBLISHER` и `WINDOWS_STORE_DISPLAY_NAME` соответственно.
2. Запусти `desktop-store.yml` из проверенного коммита с `submission=true`. Без флага создаётся только контрольная сборка `Linnex.Desktop.Validation`. Версия MSIX вычисляется из Cargo как `(major + 1).minor.patch.0`, чтобы первая часть была положительной, а четвёртая оставалась у Store. Проверь рост версии перед отправкой.
3. Загрузи `.msixbundle` из `Linnex-Partner-Center-unsigned` в черновик Partner Center. Обоснуй `runFullTrust` работой Win32-приложения с треем, локальными проектами и IDE-агентом. Проверь установку, вход, регистрацию и удаление интеграций IDE, обновление и удаление пакета в закрытом тестировании. До сертификации и подписи Microsoft пакет не распространяй.
