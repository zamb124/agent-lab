---
name: desktop-engineer
description: "Сборка, локальный запуск, e2e и релиз Linnex Agent: Cargo workspace desktop/, сайдкар IDE-агента, подпись macOS, автообновления, установщики. Использовать при правке desktop/**, desktop-ci, desktop-release, подписи, нотаризации и тестах окна."
---

# Desktop Engineer

Процедуры Linnex Agent. Нормы — в `.cursor/rules/desktop.mdc`; скил их не пересказывает.

## Локально

Из корня репозитория. Сайдкар и бандл окна собираются до компиляции `src-tauri`.

- `make desktop-dev` — окно с hot-reload.
- `make desktop-lint` — `cargo fmt --check` и `cargo clippy --workspace --all-targets -D warnings`.
- `make desktop-test` — `cargo test --workspace --locked`.
- `make desktop-build` — релизный установщик текущей ОС. Подпись обновлений читает `TAURI_SIGNING_PRIVATE_KEY`; ключ лежит в `~/.tauri/linnex-agent-updater.key` и в git не входит.
- `npm run build:desktop-ui` — только бандл окна в `desktop/ui-dist`.
- `uv run python -m scripts.build.wire_types --client` — перегенерация контракта после правки моделей платформы; `--check` сверяет без записи.
- `uv run python -m scripts.build.desktop_sidecar` — сайдкар `linnex-agent` под хост.

Тулчейн — `desktop/rust-toolchain.toml`. `cargo` запускается из `desktop/`, не из `src-tauri`.

## Прокси

На dev-машине `HTTP_PROXY` уводит `reqwest` на удалённый прокси, включая `127.0.0.1`. Продуктовый клиент прокси уважает. Тест ядра и e2e-драйвер обнуляют `HTTP_PROXY`/`HTTPS_PROXY` и ставят `NO_PROXY`.

## e2e окна

`make test-up`, затем `uv run pytest tests/ui/desktop -q`. Мок `window.__TAURI__` ходит в пример `desktop/crates/linnex-core/examples/core_stdio.rs`: вход, файлы и подтверждения исполняет ядро. Пример собирается самим тестом.

## Релиз

Workflow `.github/workflows/desktop-release.yml`, запуск вручную. Версия — `[workspace.package] version` в `desktop/Cargo.toml`; тег `linnex-agent-v<версия>` создаёт workflow, занятый тег роняет сборку. Релиз остаётся черновиком, пока smoke на macOS, Windows и Linux не прошёл.

Секреты репозитория, без них job падает:

- `TAURI_SIGNING_PRIVATE_KEY` и `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` — подпись `latest.json`.
- `MACOS_CERTIFICATE_P12`, `MACOS_CERTIFICATE_PASSWORD` — Developer ID Application.
- `APPLE_ID`, `APPLE_ID_PASSWORD`, `APPLE_TEAM_ID` — нотаризация.

Windows выпускается без подписи кода: это исключение `desktop.mdc`, шаг подписи не пропускается молча. Сертификат Windows в релиз добавляется только после решения владельца.
