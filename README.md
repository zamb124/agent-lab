# Linnex

Платформа для создания ИИ-агентов, командной работы и управления данными компании.
Агенты в Flows работают с документами, семантическим поиском, NetWorkle и задачами. В Sync команда обсуждает работу и общается с агентами.

## Локальный запуск

Понадобятся Python 3.14t, uv, Node.js с npm, Docker Compose и mprocs.

```bash
uv python install 3.14t
uv sync --python 3.14t --group browser
cp -n conf.local.json.example conf.local.json
```

Заполните локальные настройки и ключи в `conf.local.json`. Приоритет настроек описан в [правилах конфигурации](.cursor/rules/configuration.mdc).

```bash
make dev-up   # Инфраструктура, миграции и настройка OpenFGA
make app      # Сборка UI, сервисы и воркеры в mprocs
```

Для запуска одного сервиса используйте `uv run python -m scripts.dev.run flows`.
Список процессов находится в [скрипте запуска](scripts/dev/run.py), порты и назначение сервисов — в [описании платформы](.cursor/rules/main.mdc#сервисы-и-стек).

## Разработка

| Команда | Что делает |
|---|---|
| `make help` | Показывает доступные команды |
| `make lint` | Проверяет Python, TypeScript и правила проекта |
| `make lint-ts` | Проверяет фронтенд |
| `make migrate` | Применяет миграции Oxyde |
| `make migrate-new s=shared` | Создаёт миграцию для выбранной [сервисной базы](migrations/services.json) |
| `make dev-down` | Останавливает инфраструктуру разработки |

Перед прямым запуском pytest поднимите тестовый стек. Например, для NetWorkle выполните

```bash
make test-up
uv run pytest tests/networkle/ -q
```

Для полного прогона используйте `make test`, для браузерных сценариев — `make test ONLY=ui`.
Подробнее о [тестировании](.cursor/rules/testing.mdc), [фикстурах](tests/fixtures/README.md) и [UI-тестах](tests/ui/README.md).

## Документация

`make doc` собирает портал на русском и английском в `documentation-dist/`.
После сборки запустите `make doc-serve` для локального просмотра.

| Раздел | Материалы |
|---|---|
| Интеграции | [Быстрый старт A2A](docs/quickstart.md), [OpenAPI](docs/openapi/) |
| Пользовательские инструкции | [Исходники портала](doc-sources.md), [сценарии](docs/scenarios/), [разделы и уроки](docs/scenarios/taxonomy.yaml) |
| Устройство платформы | [Архитектура](.cursor/rules/architecture.mdc), [базы данных](.cursor/rules/database.mdc), [фронтенд](.cursor/rules/frontend.mdc) |
| Сервисы | [Flows](.cursor/rules/flows.mdc), [NetWorkle](.cursor/rules/networkle.mdc), [RAG](.cursor/rules/rag.mdc), [Sync](.cursor/rules/sync.mdc), [LitServe](apps/provider_litserve/README.md) |
| Клиенты | [Linnex Desktop](.cursor/rules/desktop.mdc), [iOS и Android](mobile/README.md) |
| Правила разработки | [Вход в репозиторий](AGENTS.md), [правила по доменам](.cursor/rules/) |

## Развёртывание

Платформа разворачивается в MicroK8s с помощью [Helm-чарта](deploy/helm/agent-lab/).
[Подготовка кластера](deploy/cluster-setup.md) описывает первоначальную настройку.
Порядок выпуска через `make prod`, диагностика и откат описаны в [руководстве по деплою](deploy/README.md).

## License

Copyright (c) 2024-2026 Шведов Виктор Викторович.

Исходный код Платформы распространяется под [Elastic License 2.0](LICENSE)
(SPDX: `Elastic-2.0`). Это source-available лицензия, **не** OSI open source: запрещено
предлагать продукт третьим лицам как hosted или managed service с существенной частью
функциональности платформы.

Сторонние компоненты и зависимости — в [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
