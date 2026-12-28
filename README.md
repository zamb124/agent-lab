# Linnex

Платформа для создания ИИ-агентов, командной работы и управления данными компании.
Агенты в Flows работают с документами, семантическим поиском, NetWorkle и задачами. В Sync команда обсуждает работу и общается с агентами.

## Локальный запуск

Понадобятся Python 3.14t, uv, Node.js с npm, Docker Compose и mprocs.

```bash
export PYTHON_GIL=0
uv python install "$(cat .python-version)"
cp -n conf.local.json.example conf.local.json
```

В Linux выполни `uv sync --locked`. На macOS ARM64 установи Xcode Command Line Tools и CMake. При первом `make dev-up`, `make app`, `make test-up` или `make test` платформа собирает недостающее колесо ONNX Runtime для Python 3.14t из проверенной ревизии. Сборка занимает несколько минут. Кеш находится в `$PLATFORM_RUNTIME_DIR/wheels` (по умолчанию `~/.cache/agent-lab/runtimes/wheels`). При наличии совместимого колеса в `uv.lock` используется оно.

На macOS запускай отдельные команды в подготовленном окружении через `uv run --no-sync`. Обычный `uv sync` требует колесо из реестра даже после локальной сборки. Проверка режима после импорта приложения — `uv run --no-sync python -c 'import sys, apps.flows.main; print(sys._is_gil_enabled())'`. Ожидается `False`.

Заполните локальные настройки и ключи в `conf.local.json`. Приоритет настроек описан в [правилах конфигурации](.cursor/rules/configuration.mdc).

```bash
make dev-up   # Инфраструктура, миграции и настройка OpenFGA
make app      # Сборка UI, сервисы и воркеры в mprocs
```

Для запуска одного сервиса используйте `uv run --no-sync python -m scripts.dev.run flows`.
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
uv run --no-sync pytest tests/networkle/ -q
```

Команды `make test` и `make tests` запускают полный набор, включая UI, мобильные устройства и все три профиля k6. Для отдельной проверки UI используйте `make test ONLY=ui`.

В `reports/tests/<id>/summary.json` поле `functional_seconds` показывает время функциональных проверок и UI после готовности стенда. Цель — 300 секунд. Поле `after_stack_seconds` включает нагрузку. Успех всего прогона подтверждает только `full_passed`.
Подробнее о [тестировании](.cursor/rules/testing.mdc), [фикстурах](tests/fixtures/README.md) и [UI-тестах](tests/ui/README.md).

## Документация

`make doc` собирает портал на русском и английском в `documentation-dist/`.
После сборки запустите `make doc-serve` для локального просмотра.

| Раздел | Материалы |
|---|---|
| Интеграции | [Быстрый старт A2A](docs/quickstart.md), [OpenAPI](docs/openapi/) |
| Пользовательские инструкции | [Исходники портала](doc-sources.md), [сценарии](docs/scenarios/), [разделы и уроки](docs/scenarios/taxonomy.yaml) |
| Устройство платформы | [Архитектура](.cursor/rules/architecture.mdc), [базы данных](.cursor/rules/database.mdc), [фронтенд](.cursor/rules/frontend.mdc) |
| Сервисы | [Flows](.cursor/rules/flows.mdc), [NetWorkle](.cursor/rules/networkle.mdc), [RAG](.cursor/rules/rag.mdc), [Sync](.cursor/rules/sync.mdc), [Inference](apps/inference/README.md) |
| Клиенты | [Linnex Desktop](.cursor/rules/desktop.mdc), [iOS и Android](mobile/README.md) |
| Публикации и продвижение | [Приложения, каталоги, материалы и регистрации](docs/publications/README.md), [MCP, плагины и навыки](docs/publications/mcp/README.md) |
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
