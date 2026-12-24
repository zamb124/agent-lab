# Тесты: стек, прогоны, триаж

Процедура. Нормы (моки, изоляция, фикстуры, таймауты, стиль теста) — `testing.mdc`; lint до тестов — `main.mdc` § Lint gate. Здесь — как поднять стек, выбрать прогон и разобрать падение.

На Apple Silicon `make test-up` готовит окружение Python 3.14t и недостающее колесо ONNX Runtime. Следующие команды `uv run` выполняй с `--no-sync`. Переход на обычный Python или исключение группы Inference недопустимы.

## Новый тест

1. Найди владельца в `testing.mdc` § Фикстуры, [каталоге фабрик](../../../../tests/fixtures/README.md) и ближайшем `conftest.py`. Передай только отличия. Общую подготовку вынеси к владельцу в модуль без тестов. Проверь `tests/scripts/test_fixture_ownership.py`. Для Lara бери `lara_owner`, для своего пакета — `install_bundle` в `async with principal.context()`. Для UI выбери минимальную подготовку по таблице фикстур.
2. Перед вызовом инструмента создай состояние через `signed_workflow`. Для гостевого SDK выбери `sdk` или `library_sdk` по [каталогу](../../../../tests/fixtures/README.md). Для каждого случая укажи ожидаемый результат. Проверь изоляцию данных, условие окончания ожидания и очистку при сбое → `testing.mdc` § Параллельный прогон.
3. Если на машине есть другие запуски, используй `make tests ONLY="путь_к_тесту путь_к_соседнему" WORKERS=2 WAIT_FOR_STACK=1`. Координатор удерживает стенд от подготовки до очистки. На выделенном готовом стенде запусти тест с соседними через `uv run pytest -n2 --dist=load --reruns 0` с путями к тестам. При изменении фикстур или фабрик добавь `tests/scripts/test_fixture_ownership.py` и `tests/scripts/test_shared_setup.py`. Для общей подготовки добавь `tests/scripts/test_scheduling.py`. Проверь на трёх воркерах, что после публикации оба читателя стартуют, пока первый тест ещё выполняется.
4. В `summary.json` проверь `pytest_suites`. Для каждого набора нужны пустой `not_collected` и `verified=true`. Если сбор неполный, найди первый отсутствующий тест в `pytest.log`. В `resources.json` проверь статус общего ресурса, в `merged.json` найди ожидающего и владельца по `waiting` и `held_by`. При замедлении, сбое или повторном запуске ресурса сравни с `-n0 --reruns 0` на том же стенде. Найди причину по разделу «Живой тайминг», исправь её и повтори параллельную проверку. Если несколько вызовов замедлились одновременно, проверь загрузку общего CDP, занятость слотов Kata и очередь Flows. Ограничивай выдачу задач до захвата ресурса.
5. Если воркер исчез, сопоставь последний `platform_test_hang_guard_gw*.json` с `pytest.log`. Воспроизведи зависание вместе с соседним тестом. Проверь, что отмена освобождает ресурс, сосед завершается, а `lost_workers` пуст. Повторы подключения должны делить один бюджет.

При добавлении примера Flows вызови `editor_examples.run` с литералом имени в `tests/flows/test_code_example_templates.py`. Проверь результат на всех языках и публикацию обеих сборок в `tests/sandbox/test_sdk_project.py`. В `resources.json` сверь один `sdk-manifest` на прогон и по одному `editor-templates` на каждый запрошенный язык. Проверяй методы SDK в `tests/capabilities/test_language_capabilities.py` вместе с `tests/core/capabilities/test_lsp_workspace.py`. Оба потребителя используют один `sdk-documentation` на язык.

Для выдачи ссылки на диалог Flows бери `share_session`, для проверки отсутствующей сессии — `share_flow`. При новом косвенном вызове Sandbox проверь учёт слота по `testing.mdc` § Параллельный прогон.

В проверках Router и Billing запроси `usd_rub_rate`. Сверь `rate_id` в тарифе и одну публикацию `usd-rub` в `resources.json`. Для циклов навигации используй `js_page_url` и общий CDP. Публичный сайт проверяй отдельным сценарием.

Для браузера выбери [фабрику страницы](../../../../tests/fixtures/README.md#выбор-фабрики). При зависании сравни `timing BLOCKED`, этап теста и владельца ресурса. Для `-n1` в `merged.json` должен быть только `gw0`. Сверь подслучаи отдельно от этапов родительского теста.

Проверяй Geo вместе с `tests/shop/test_shop_delivery_zone.py::TestCourierEta` и `tests/ui/e2e/test_geo_map_widget_e2e.py::TestOverviewRealData`. Для чтения общего справочника в Shop и UI используй `geo_directory_ready`. После enqueue дождись результата своей задачи до очистки. Проверь единственную запись `geo` в `resources.json` и отсутствие пересечения публикаций с чтением карты в `pytest.log`.

При проверке Flows вызывай `await lara_employee(branch, queue)`, `await lara_as_owner(branch, queue)`, `await embeds.session()` или `await stream_embeds.session()` по [каталогу](../../../../tests/fixtures/README.md#выбор-фабрики). В Search бери `search_di` и `ingest_runet_document`. Повторную подготовку общих данных и удаление чужих данных запрещай при ревью.

Для исполнения ноды бери `runtime_node(di, LlmNode, node_id, config)` из `tests/flows/fixtures/nodes.py`. Передавай поля без `node_type`. Для готового `NodeConfig` бери `configured_node`. Проверь `tests/scripts/test_fixture_ownership.py`.

Узел кода собирай через `runtime_code_node`. Пометь реальное исполнение `sandbox_vm`, укажи `slots` по пику одновременных VM. Для чтения каталога используй `discover_live_catalog(provider)`. В `resources.json` проверь одну публикацию на провайдера и одну сборку `native-registration` для обеих ОС. Токен устройства всегда получай в своём сценарии.

## Изменения входа FLOWS

После `make test-up` проверь `uv run pytest tests/core/a2a tests/flows/a2a_conformance tests/flows/core/clients/test_streaming.py tests/flows/integration/test_channel_parity_matrix.py tests/flows/integration/test_scheduler_integration.py -q`. При изменении потоков проверь пропуск, дубль, потерю финальной публикации и переподписку на реальных Redis и PostgreSQL. Клиентские сценарии и пути запуска перечислены в `apps/flows/docs/triggers_runtime_matrix.md`. Для Desktop отдельно запусти `cargo test --locked -p linnex-core` в `desktop/`.

## Какой прогон

Для Sandbox запусти в `apps/sandbox` команды `cargo test --workspace --locked` и `cargo clippy --workspace --all-targets --locked -- -D warnings`. После `make test-up` проверь пользовательские программы на узле через `uv run python -m scripts.testing.sandbox_latency --wait-for-stack --count 3 --hot` и полный HTTP-вызов через `uv run python -m scripts.testing.sandbox_load --count 30 --clients 1 4`. В отчёте раздели время прогрева, назначение готовой VM и выполнение, укажи язык, параллелизм и число успешных запусков.

Для времени Sandbox после `make test-up` запусти `uv run pytest tests/core/billing tests/frontend/api/test_billing_api.py tests/sandbox/guest/test_code_agent_gaps.py -q`. Проверь общую границу пакета при конкуренции, смену месяца, повторный settlement и отсутствие начисления за попадание в кэш.

| Изменение | Прогон |
|---|---|
| Узкая правка домена | `make test-up` один раз, затем `uv run pytest tests/<домен>/ -q` |
| DI, транспорт команд, контракт, runtime, тестовая инфраструктура | архитектурные тесты (§ Архитектурные тесты), затем `make test` |
| Нужен coverage или менялись тестовые гейты | `make test` |
| UI | § Слои UI-тестов |

## Тестовый стек

`make test-up` (`mk/test.mk`) — единственный путь поднять стек. Шаги по порядку:

1. `scripts.testing.stack up --infra` захватывает общую с pytest блокировку. Если выбран Sandbox, проверяет узел Kata и восстанавливает управляемый SDK до сброса стенда.
2. Подготовка runtime, сборка UI и остановка предыдущего стека.
3. Очистка процессов по каталогу Granian и TaskIQ и их дочерним PID. Для просмотра кандидатов используй `uv run python -m scripts.testing.stack cleanup --dry-run`.
4. `uv run python -m scripts.testing.ensure_compose_images` — local-first pull-or-build exact images из `linnex.cr.cloud.ru`, файл `.env.test-compose-images`. GitHub CLI/GHCR не нужны; registry auth требуется только при cache miss/pull/push и берётся из docker config, `CLOUD_RU_KEY_ID`/`CLOUD_RU_KEY_SECRET` или macOS keychain `cloudru-linnex`. Отсутствующий exact tag не подменяется `latest`, а собирается локально.
5. `docker-compose -f docker-compose-test.yaml up -d` — Postgres `:54322`, Redis `:63792`, redis-realtime `:63793`, Centrifugo `:19000`, SeaweedFS `:19002`, OnlyOffice `:18088`, Router и Inference, `test-a2a-agent` `:18052`, LiveKit, Loki, Tempo, Alloy, Grafana.
6. `uv run python -m scripts.testing.db_reset` (`scripts/testing/db_reset.py`) — TRUNCATE managed-таблиц всех баз и Redis FLUSHDB. Backend Postgres завис в `BgworkerShutdown` и `pg_terminate_backend` не снимает lock'и — скрипт делает один `docker restart agentlab_postgres_test` и повторяет drain.
7. `uv run python -m scripts.testing.migrate` (`scripts/testing/migrate.py`) — цепочка миграций всех сервисных баз и сид компании `system`.
8. OpenFGA — `openfga-migrate-test` и `openfga-test` (`:9093`), `scripts/dev/openfga_env_bootstrap.py` пишет store и модель в `reports/openfga-test.env`.
9. Параллельный запуск Granian и TaskIQ, проверка готовности, публикация и выполнение программы в Sandbox. Готовность фиксирует манифест `/tmp/platform_test_stack.json` (`pytest_workers_requested`, `stack_scale_factor`, `stack_capacity`).

```bash
make test-down                                   # test_stack down + compose stop
uv run python -m scripts.testing.stack status       # состояние процессов по манифесту
tail -f /tmp/platform_test_stack/<name>.err      # логи процесса стека (<name>.log / <name>.err)
```

Readiness стека — 180 с (`STACK_READINESS_TIMEOUT_SEC`), для исполнения модели отдельно проверь доступность ревизии через Router: десятки granian и TaskIQ-процессов импортируются одновременно около двух минут, 90–120 с ложно роняют поздние `worktracker`, `sandbox`, `idle_worker`. Readiness-фикстуры pytest ретраят 30 с: стек уже поднят, но под stampede старта xdist health отвечает не сразу.

Смена кода воркера или reader'а — перезапуск стека (`make test-up`): процессы стека не перечитывают код.

Postgres теста: `max_connections=800`, `shm_size: 1g`, данные в named volume `postgres-test-data`. Смена `max_connections` или `auto_explain` — `docker-compose -f docker-compose-test.yaml up -d --force-recreate postgres-test` (PGDATA сохраняется); полный wipe данных — только явный `down -v`. Дефолтный `/dev/shm` Docker (64M) под `-n10` даёт `DiskFullError`.

## Профили `make test`

`make test` и `make tests` вызывают `scripts.testing.run`. Один контроллер держит блокировку стенда на время подготовки, тестов и завершения. Статические проверки, SDK, Cargo и веб-тесты выполняются параллельно со стендом. В общей коллекции pytest участвуют все маркеры, Playwright, SDK pilot и voice. Варианты с симуляторами и нагрузкой используют отдельные процессы и каталоги.

`make test ONLY=ui` запускает веб-проверки, Desktop и Python UI. `make test ONLY=sandbox` проверяет матрицу инструментов и языков. Для одного пакета, файла или nodeid используй `make test ONLY=tests/flows/api/`. Срез не подтверждает прохождение всей платформы.

Для Rust сервисов используй `make test ONLY=rust`, для Desktop — `make test ONLY=desktop-rust`. Проверь в `summary.json` три этапа каждой цели — список, запуск и сверку. Для Desktop нужны `codex`, `claude`, `copilot` и `opencode` в `PATH`.

`WORKERS=N` задаёт число воркеров. Значение по умолчанию определяется процессором и RAM. `PROFILE=1` добавляет профили PostgreSQL, xdist и runtime. Полный запуск собирает покрытие Python и Vitest. `PYTEST_COMMAND_TIMEOUT_SECONDS` ограничивает процесс pytest и его дочерние процессы. Полный прогон ждёт стенд по умолчанию. Для среза с `ONLY` включи очередь через `WAIT_FOR_STACK=1`. Для отказа без ожидания задай `WAIT_FOR_STACK=0`.

В `reports/tests/<id>/` сравни `inventory.json` до сбора с `collected.json`, `results.json` и `junit.xml`. При изменении выбранных исходников повтори прогон на стабильном дереве. В `summary.json` отдели очередь `stack-wait` от работы стенда. В `resources.json` проверь `readiness` и ожидание `pytest-dispatch` после сбора. Время перекрывающихся этапов не суммируй. Для каждого nodeid обязательны успешные setup, call и teardown. Пропуск, повтор, ошибка и расхождение коллекций проваливают прогон. Дополнительные требования окружения перечислены в `docs/research/testing/README.md`.

## Ёмкость стека

На 3.14t у каждого HTTP-сервиса один ASGI-цикл и два потока runtime Granian. Пулы БД, Redis и OpenFGA привязаны к циклу. Для параллелизма меняй `WORKERS`, число потребителей TaskIQ и лимит сборок Sandbox. Проверь фактические значения в `stack_capacity` и очередь по каждому сервису. Расчёт и параметры стресс-профиля см. в `scripts/testing/stack.py`.

Обновляй Playwright одновременно в `uv.lock` и `package-lock.json`. Для Python и Node используй общий кеш браузеров. Chromium и WebKit готовят `make test-up` и координатор перед UI. Проверка версий — `tests/scripts/test_dependency_groups.py`.

Бери HTTP и TaskIQ через `live_stack` в сервисных фикстурах. В управляемом запуске готовность проверяет стек. Отдельный pytest после `make test-up` проверяет адрес или очередь при первом обращении.

Для платформенного S3 используй [фабрику ключей](../../../../tests/fixtures/README.md#выбор-фабрики). Если контракт требует фиксированного пути, очищай созданные объекты в `finally`.

Для реальной очереди Flows в integration укажи `real_taskiq` и запроси `queued_flows`. Вызови `await queued_flows.tool(config, args)` или создай `session = queued_flows.session(flow_id)` и вызови `await session.send(text)`. Сохраняй сессию для ответа на запрос ввода. Для нового сценария создавай новую.

Для скрытого запуска VM через Flows укажи `pytest.mark.sandbox_vm`. Фикстуры `queued_flows` и `evaluation_flow` резервируют по одному месту автоматически. Нативное окно учитывается одновременно с VM. Для двух одновременных VM укажи `slots=2`. Для `cross_language_tools` это делает планировщик. В `resources.json` проверь одну запись `cross-language-tools` со статусом `ready`. Для сценария, занимающего весь пул, укажи `exclusive=True`. Готовность сервиса через `require_sandbox` сама по себе не резервирует VM. В UI учитывай транзитивные зависимости, включая `director_flow`. Указывай фактическую потребность графа в VM. Бюджет параллельных вызовов для вложенной виртуализации рассчитывает `local_guest_budget` по профилю Lima.

Для Codegen используй `codegen_request` и `python_codegen_responses` из `tests/capabilities/requests_factory.py`. При проверке отказа исключи ложный успех на HTTP 500.

При таймауте Sandbox раздели загрузку зависимостей, установку образа, очередь контроллера, назначение VM и исполнение. Сверь свободные слоты узла, занятые сборки и время ответов сервисов, вызываемых через capabilities.

## Таймауты пакетов

Лимиты ставит `pytest_collection_modifyitems` в `tests/conftest.py` (для пакета без своего маркера); UI E2E — `tests/ui/e2e/conftest.py`, realtime — `tests/realtime/conftest.py`.

| Пакет | Лимит | `func_only` |
|---|---|---|
| `@pytest.mark.real_taskiq` | 180 с | `False`: setup `networkle_client`/`rag_worker` под `-n10` и shared Postgres дольше 5 с |
| `tests/networkle/e2e/**` | 120 с | `False`; перекрывает более короткий маркер и `func_only=True`, явный ≥120 с с `func_only=False` не трогает |
| sandbox: `tests/capabilities/**`, `tests/flows/integration/**`, `tests/flows/e2e/**`, `_SANDBOX_TEST_PREFIXES` | 180 с | `True` |
| RAG global maintenance (`tests/core/rag/test_execute_reembed_tick_integration.py`, `delete_orphan_company_chunks` в `tests/rag/test_pgvector_provider.py`) | 120 с | `False` |
| `tests/core/websocket/test_notification_e2e.py` | 120 с | `False` |
| `tests/sync/db/**`, `tests/files/**`, `file_retention_purge` в `tests/idle/test_idle_worker_tasks.py` | 60 с | `True` |
| `tests/flows/api/test_a2a.py`, `tests/flows/api/test_flows_variables.py`, `tests/flows/api/test_sessions_api.py`, `tests/flows/core/db/test_session_repository_search.py`, `tests/frontend/api/test_public_search_session.py` | 60 с | `True` |
| `tests/flows/api/test_flow_ui_shares.py`, `tests/flows/api/test_reload_flow_from_bundle.py`, `tests/flows/api/test_company_init_commands.py`, `tests/core/clients/test_sync_client.py` | 60 с | `True`; in-process A2A flow exec / bundle reload / реальный HTTP под xdist — без бюджета pytest-timeout флагает на 5 с, hang_guard убивает воркер на +15 с (каскад рестартов) |
| `tests/core/integrations/test_google_workspace_emulator_auth.py`, `tests/frontend/test_team_act_as.py` | 30 с | `True` |
| `tests/realtime/**` | 20 с | — |
| `tests/ui/e2e/**` | 15 с, до 360 с по `scenario(timeout_seconds=N)` или маркеру | `True` |

Почему NetWorkle e2e — 120 с с `func_only=False`: setup `networkle_client` и note-analyze через `networkle_worker` под `-n10` не укладываются в 60 с; module `pytestmark = timeout(20)` давал FAILED на call и ERROR на setup. Это потолок зависания, а не бюджет тела: poll `_analyze_note` — 90 с (`tests/networkle/e2e/test_05_ai_analysis.py`), бюджет A2A GetTask — `analysis_a2a_timeout_seconds` (90 с, `apps/networkle/config.py`). Долгий note-analyze лечится причиной:

- очередь `flows_worker` (ёмкость, § Ёмкость стека);
- `remote_flow` в одиночном шаге графа читает Agent Card для выбора push. Проверять один SendMessage и отсутствие новой отправки при resume → `a2a.mdc`.
- `GET /flows/` не делает Check всего каталога: окна `page_viewable_flow_ids` и BatchCheck OpenFGA порциями; полный Check каталога под `-n10` занимает store, note-analyze висит до poll;
- `MockLLM` не режет stream на 2–5 символов: каждый чанк — durable emit, мелкие чанки держат NetWorkle analyze `llm_node` около 80 с;
- NetWorkle lifespan N granian: `session_advisory_lock` (`core/db/advisory_lock.py`, отдельное соединение) и UniqueViolation `company_mapping` как успех; `CompanyInitService.initialize_company` в pytest — insert-only (`reseed=False`);
- knowledge-import e2e не применяет seed `sales`: минимальный шаблон + `note`/`meeting`/`task`.

Почему sandbox — 180 с с `func_only=True`: пакеты autouse-зависят от HTTP `sandbox_services` (один адрес на 9029); глобальные 5 с дают ложный timeout, а не сигнал зависания runner. Изоляция code-node NetWorkle — около 33 с; httpx2 `timeout` на `POST /flows/api/v1/code/execute` и `POST /flows/api/v1/code/lsp/session` — тоже 180 с (60 с на живом `:9001` под `-n10` даёт ReadTimeout в очереди granian).

Прочие ожидания: HTTP-фикстуры `*_client_http` — timeout 60 с (очередь granian, не бюджет графа); A2A HTTP e2e длинного графа — `returnImmediately` + GetTask poll 60 с (`a2a_wait_task_completed`, `tests/flows/_a2a_v1.py`), blocking `SendMessage` держит flows granian и под `-n10` даёт `httpx2.ReadTimeout`; пока задача в `TASK_STATE_SUBMITTED`/`TASK_STATE_WORKING`, poll пропускает ответ с `result: null`; `wait_result` TaskIQ — `TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS` (90 с, `tests/fixtures/taskiq_timeouts.py`); tracing `_wait_spans` для graph-path ждёт `required_operation_substrings` до 30 с, а не первый span.

## Триаж падения

Если пройден рубеж 300 с, проверь `functional_overrun` в `summary.json`. Сопоставь `owners` и `waiting` с `native-slots.jsonl`, для браузера найди `timing LIVE` в `browser.log` и `touch.log`. Снимок не подтверждает полноту прогона.

1. В `reports/tests/<id>/failures.jsonl` контроллер сразу пишет ID, воркер, этап и причину каждого сбоя или пропуска. При зависании сверяй `pytest-hung-worker.txt` и `platform_test_hang_guard_events.jsonl` в каталоге прогона. Проверяй `timing BLOCKED` и владельца ресурса до изменения кода. Не увеличивай таймаут для обхода очереди.
2. Логи процессов стека — `/tmp/platform_test_stack/<name>.err`; readiness и ёмкость — `uv run python -m scripts.testing.stack status`, `/tmp/platform_test_stack.json`.
3. Отчёты этапа 1 — `reports/pytest_workers_profile/latest/report.html` (`stack_undersized`, `likely_parallelism_failure`, `xdist_bottleneck`, `hang_guard_kills`, `worker_restarts`, `low_worker_utilization`, `phase1_truncated`; метрики `worker_utilization` = сумма времени junit / (workers × wall), wall из events.jsonl, `tests: executed/collected` — conftest пишет все собранные nodeids в `/tmp/platform_test_collected_nodeids.json`) и `reports/db_test_profile/latest/report.html` (медленные запросы).
4. Если сбой воспроизводится только под xdist, проверь изоляцию данных, владельца общего ресурса и ёмкость стека. Если и отдельно, проверь контракт и готовность зависимостей.
5. `ReadTimeout`, `TaskiqResultTimeoutError`, задача `running` до конца poll — очередь воркера, HOL granian, лишний запрос или Check OpenFGA (§ Таймауты пакетов), а не лимит.
6. При 403 в Secrets, Files, RAG или Namespace проверь членство, создание через `NamespaceService` и совпадение `user_id` в `workflow_state` с пользователем запроса.
7. `RuntimeError: tool authz gate is not bound` в unit-тесте тула — фикстура `flow_tool_authz_context` (`tests/flows/_tool_authz_context.py`); in-process interrupt e2e — `user_id="test-user"` + `sync_company_member_roles` и явный `llm.provider=mock`.
8. `A2A Task identity belongs to another scope` — захардкоженный `task_id` без `unique_id` встретил leftover projection в общей БД.
9. `assert 0 >= 1` / `queue exhausted` в NetWorkle — фоновый side-effect снял FIFO теста: у side-effect свой scope `{parent}:{kind}`.
10. После починки — `make test` или целевой набор под `-n $(WORKERS)`.

## Живой тайминг

Координатор обновляет прогресс каждые 5 с. Если этап длится от 10 с, строка показывает воркер и название самого долгого этапа. В pytest считаются уникальные тесты с завершённым teardown, UI входит в это число. В browser и touch единица — пара файла и браузера. Проценты показывают завершение, успех подтверждает итоговая сверка. При `stack-wait BLOCKED` pytest не стартует. Без запуска pytest покрытие и матрица Files получают статус `BLOCKED`.

- В `timing LIVE` найди воркер, тест и участок. Для `setup` и `teardown` сравни `fixtures=` и `scope`. Стоимость сессии попадает на первый и последний тест воркера. Для `call` проверь запросы, очередь и ожидаемый эффект.
- При `timing BLOCKED` сопоставь `waiting` и `held_by` в `merged.json` → `waits`. Для PostgreSQL проверь `blocked_by`. Строка `timing WAIT` без PID блокирующей сессии не доказывает взаимную блокировку. Поле `xact` показывает возраст транзакции. При `convoy` без подтверждённой блокировки сравни загрузку и длительности с одиночным запуском при одинаковом покрытии. При `scheduler_hold` проверь распределение случаев по воркерам.
- В `reports/tests/<id>/resources.json` сверь владельца и число запусков каждого ресурса по ключу и профилю. Для ожидания стенда смотри PID владельца в stderr.
- Отчёт без перезапуска — `uv run python -m scripts.testing.timing_report --dir <каталог>`. Ищи `platform_test_timing_<pid>` в `TEST_RUN_DIR` или `/tmp`.

- Запускай сценарии устройств через `device_cases`. Новый эмулятор, симулятор или нативную сборку подключай к `Run.native_slots`. Сверяй `native_jobs` и время ожидания места в `summary.json`.
- При прерывании проверь `evidence` и последние `*.heartbeat.json`. В `active` указаны воркер, этап и текущая фикстура. Успех подтверждают только полные результаты и JUnit.
- При `lag=0` проверь `pending`. В `summary.json` найди этап с высоким `max_sampled_idle_ms`. В `taskiq.jsonl` сравни ID, потребителя и число доставок. Проверь занятость VM и блокировки БД. Пропуск замера не означает пустую очередь.
- Для Evaluation используй `evaluation_flow` или `slow_evaluation_flow`. Новому варианту нужен общий `evaluation_fixture` и учёт в `GUEST_FIXTURES`. Для проверки выбора Router без override компании используй `seed_principal(..., platform_llm=True)` только с новой частной компанией. Не удаляй метаданные через monkeypatch.
- Для независимых загрузок используй `run_bounded_map` с лимитом по ресурсу. Упорядоченные границы страниц и транзакций оставляй последовательными.

## Рецепты

- **LLM Proxy** — для чтения каталога Office бери `office_catalog_bearer`. Для изменения каталога или запуска Lara используй свою компанию и `seed_public_flows` только на нужном тесте. Проверки авторизации и `auto` не требуют установки Lara.

- **Полный E2E flows** (webhook → `process_flow_task` → LLM → channel HTTP): без `real_taskiq`; `sync_tools` исполняет доставку `FlowDispatch` in-process, ответы — `mock_llm_redis`. Доставку через брокер и webhook проверять с `real_taskiq` и реальным HTTP.
- **Воркер с MockLLM** (`@pytest.mark.real_taskiq` + `mock_llm_redis`): воркер читает FIFO после `init_worker_testing_mock_llm` (`core/tasks/worker_bootstrap.py`) на старте; пример — `tests/rag/test_index_file_extract_e2e.py` (+ `rag_worker`).
- **Консоль Router**. Сохрани отдельный тест пустого каталога. Для сквозного пути проведи браузер и Rust через один Frontend, сверь каталог SDK с выбором в форме, квитанцию по ID запроса и отсутствие отправки после отзыва. Не добавляй тестовых маршрутов в продукт.
- **Эмбеддинги RAG** проходят через Router с контекстом участника компании. Фикстура `rag_provider_pgvector` использует `Principal.context()`. Тестовый Inference с `backend=placeholder` вычисляет детерминированные векторы без внешнего API.
- **Изоляция**. Передавай `platform_test_scope` через контекст задачи. Для проверки гонки создай две задачи с разными очередями, отложи отправку первой до старта второй и проверь восстановление внешнего контекста. Пример в `tests/ui/test_flows_loopback.py`.
- **Исполняемый `llm_node` с MockLLM** — эталон `tests/flows/core/tools/test_google_docs_emulator_llm.py`.
- **Handoff** — матрица и порядок очереди MockLLM → `handoff.mdc`; Flow UI conformance → `flow_ui.mdc`; A2A conformance (`tests/flows/a2a_conformance/`) → `a2a.mdc`.
- Для квоты по IP используй `asgi_client(frontend_app, peer_id=unique_id)` как в `tests/frontend/api/conftest.py`.
- **Office**: Document Server в Docker (`:18088`) обращается к office granian по `OFFICE__CALLBACK_PUBLIC_BASE_URL=http://host.docker.internal:9008`.
- **NetWorkle E2E** читает `DATABASE__NETWORKLE_URL` из `tests/fixtures/test_database_env.py` (`:54322`, база `platform_networkle`); новая миграция — `uv run python -m scripts.db.migrate upgrade --service networkle` или `make test-up`.
- **Google Workspace live** (`-m network`: `tests/core/clients/test_google_sheets_client_live.py`, `tests/flows/core/tools/test_google_sheets_integration.py`, `tests/flows/core/tools/test_google_docs_integration.py`): OAuth-токен в `GOOGLE_ACCESS_TOKEN` или `google_workspace.live_test.access_token` (`conf.local.json`; scopes documents, spreadsheets, drive.file), либо service account + `GOOGLE_IMPERSONATE_EMAIL` с Domain-wide delegation (не `@gmail.com`). Запуск — `GOOGLE_ACCESS_TOKEN=... uv run pytest -m network`.
- **Корпус FileReader** (`tests/core/files/example-docs/`, manifest `tests/core/files/corpus/overrides.yaml` + `tests/core/files/corpus/manifest_generated.py`): `make sync-example-docs`, `uv run python -m scripts.generate.corpus_manifest`, проверка — `make check-corpus-manifest`; файлы больше 5 MB — Git LFS; сверка с GitHub tree — `uv run pytest -m network`.
- **Фикстуры LLM scoring** (`tests/core/ai/fixtures/scoring/`): обновление с реальными ключами — `uv run python -m scripts.generate.llm_scoring_fixtures`, drift — `--check`; live-smoke — `tests/core/ai/test_platform_model_scoring_live.py` (`uv run pytest -m network`).
- **Сетевые тесты** (`integration`, `network`, пример `tests/core/files/test_file_writer_network.py`): входят в полный прогон, отдельно — `uv run pytest -m network`.
- **Browser runtime** использует Chromium стенда. HTTP и MCP проверяй через `browser_client_http`, адаптеры через `browser_runtime`. Уникальный ID на сессию, освобождение в `finally`. Не запускай контейнеры и не перезагружай приложение.
- **Property-based**: `uv run pytest -q tests/core/variables/test_template_scan_fuzz.py tests/core/code_contract/test_scanner_fuzz.py tests/flows/unit/test_flow_dataflow_inspector_fuzz.py`; frontend `*.fuzz.spec.ts` входит в `make test ONLY=web-unit`; воспроизводимая регрессия — `@seed(...)` Hypothesis.
- **`PytestCollectionWarning`** на доменном классе `Test*` (`cannot collect test class ... because it has a __init__`): `__test__ = False`, в Pydantic — `__test__: ClassVar[bool] = False`.
- **localhost на macOS**: granian стека слушает IPv4, `localhost` может резолвиться в `::1` — readiness и наборы URL используют `127.0.0.1`.

## Слои UI-тестов

```bash
make test ONLY=web  # сборка, типы, гейты, Vitest и WTR
make test ONLY=kit  # web и Playwright для компонентов
make test ONLY=ui   # web и весь tests/ui
# Только для выборочного сетевого запуска. Полный make test уже выбирает auto.
TEST_LIVE_MODEL=free make test ONLY=tests/ui/e2e/
make doc-screenshots
```

- После правок `apps/*/ui/index.html`, import map, базовых классов (`PlatformElement`, `PlatformModal`, `*App`) или массовой замены импортов — `make test ONLY=web`; затронуты shell или маршруты SPA — `uv run pytest tests/ui/`. Быстрый статический контроль — `make check-ui-canon`.
- В `browser.log` и `touch.log` сопоставляй строки `timing` по браузеру и файлу. Задержка до `TEST_STARTED` относится к загрузке страницы, после неё проверь сам тест. Полноту подтверждай через `verify_web`.
- В NetWorkle для UI и API вызывай `await suggest_tick(namespace)`. Фикстура создаёт одно расписание на сценарий, проверяет результат TaskIQ и отменяет расписание при очистке.
- Каждый прогон `tests/ui/e2e` пишет perf-отчёт (`tests/ui/perf/`): `reports/tests/<id>/ui-perf/<worker>/<nodeid>.json` и `reports/tests/<id>/ui-perf/SUMMARY.md` (медленные тесты, API paths, long tasks, 4xx/5xx). Порогов нет — отчёт для поиска hotspots.
- Скриншоты шагов получают явный `focus` в `ScenarioRecorder.step`; движок рисует рамку цели и удаляет её после полного viewport-снимка (`tests/ui/scenario_doc.py`).
- `README.en.md` сценария без E2E-прогона — `uv run python -m scripts.docs.regenerate_scenario_readme_en`; отключить генерацию документации — `UI_SCENARIO_DOCS=0`; авторский стандарт инструкции — скил `documentator`, UI Kit docs → `ui_components.mdc`. Гайд — `tests/ui/README.md`.
- Сборка документации — `make doc`; опубликованный URL сценария — `/documentation/scenarios/<service>/<slug>/` (теги схлопываются, группировка — на hub-странице сервиса).

## Архитектурные тесты

После изменения DI, транспорта команд или контрактов:

```bash
uv run pytest -q tests/core/di/test_service_kit.py tests/core/di/test_service_kit_boundary.py \
  tests/core/realtime/test_command_owners.py tests/realtime/ \
  tests/flows/core/test_strict_agent_architecture.py tests/core/test_wider_repo_strictness_audit.py \
  tests/core/tasks/test_taskiq_canon.py
```

| Тест | Что держит |
|---|---|
| `tests/core/di/test_service_kit.py` | autowiring по типам конструкторов, recipes, lifecycle, ошибки графа |
| `tests/core/di/test_service_kit_boundary.py` | один alias `Di` на boundary FastAPI, TaskIQ и WS-каталога команд |
| `tests/core/realtime/test_command_owners.py` | каталог владельцев `*_requested` и регистрация команд в шине |
| `tests/realtime/test_<svc>_commands.py` | тождество WS ≡ REST каждой команды сервиса (live Centrifugo `:19000` + bus `:9025`) |
| `tests/flows/core/test_strict_agent_architecture.py` | `scripts/gates/backend/strict_agent_architecture.py` без нарушений |
| `tests/core/test_wider_repo_strictness_audit.py` | аудит `scripts/gates/backend/wider_repo_strictness.py` |
| `tests/core/tasks/test_taskiq_canon.py` | registry задач, labels `enqueue`, wiring брокеров |

## Дерево `tests/`

```text
tests/
├── conftest.py            # env теста, pytest_plugins, хуки таймаутов, autouse-фикстуры, MockLLM
├── hang_guard.py          # hang-guard xdist
├── timing/                # живые setup/call/teardown, exclusive фикстур, convoy
├── fixtures/              # общие фикстуры: services, workers, clients, auth, service_processes, platform_events, эмуляторы
├── core/                  # core/* по доменам (di, realtime, authz, files, rag, ai, ...)
├── flows/                 # unit, api, core, integration, e2e, a2a_conformance, channels, tools, evals
├── networkle/ sync/ rag/ office/ wiki/ worktracker/ stock/ search/ secrets/ scheduler/ voice/ browser/ sandbox/
├── realtime/              # live WS ≡ REST каждой команды
├── capabilities/          # sandbox-контур capability + exec
├── frontend/ files/ idle/ observability/ e2e/ unit/ utils/ scripts/
├── frontend_core/         # unit (Vitest), browser (WTR), helpers
└── ui/                    # движок UI-тестов; e2e/, design-system/, perf/
```


## Проверка Sandbox

На [подготовленном узле Lima](../../../../docs/research/sandbox/local-kata.md) запусти `make test-up` один раз. Указанный вручную `LINNEX_KATA_KIT` только проверяется. Для поставки выполни `make lint-sandbox` и `make test ONLY=rust`. При изменении сборки или запуска проверь поставку по `devops-engineer`. При изменении `Task` собери обе архитектуры через `make sandbox-build` и выпусти каталоги командой `sandbox release`.

Проверь HTTP Sandbox и исполнение на выделенном узле KVM.

```sh
uv run pytest -q --reruns 0 \
  tests/flows/integration/test_code_agent_execution.py \
  tests/scripts/test_sandbox_kata.py \
  tests/sandbox/test_api.py \
  tests/sandbox/test_configuration.py \
  tests/capabilities/test_sandbox_limits_and_interrupts.py \
  tests/flows/tools/test_capability_routed_tools.py \
  tests/capabilities/test_code_lsp_language_servers.py \
  tests/sandbox/test_kata_publication.py \
  tests/sandbox/guest/test_providers.py \
  tests/capabilities/test_sandbox_exec_services.py \
  tests/flows/test_code_starter_templates.py \
  tests/flows/test_code_example_templates.py
```

- **Программы**. Запусти стартеры SDK и примеры без правок, проекты CLI и A2A из Documents. Сверь два подписанных вызова инструмента, отказ без подписи и с ограниченными правами, A2A на loopback. Измени соседнюю ноду и повтори вызов по сохранённому `program_id` без подготовки.
- **Хранилище**. В `test_concurrent_publish_uses_one_builder` проверь одну сборку при конкурентной публикации. После удаления копии с узла сравни digest, ответ и идентификатор сборочной VM. В трассе должна остаться одна сборка.
- **Пул**. Проверь разные boot ID, прогрев, вытеснение, срок резерва, повторную заявку владельца, отмену и снятие блокировок. Исключи повторное назначение VM и доступ другой компании.
- **Протокол**. При изменении контракта гостя прогони `tests/flows/e2e/test_code_agent_e2e.py`. Проверь зависание после результата, незавершённый кадр, лимит вывода и попытку завершить CLI через служебный канал.
- **Инструменты**. При изменении `tools.*` прогони `uv run pytest -n0 --reruns 0 tests/sandbox/test_tool_matrix.py` по [правилу Sandbox](../../../rules/sandbox.mdc) § Гейты. Для записи проверь чтение из другой VM и очистку через сервис-владелец. Для каталога проверь `tests/capabilities/test_code_documentation_completeness.py` на всех языках.
- **Пакеты**. С Wiki и RAG запусти `uv run pytest -n0 -m network --reruns 0 tests/sandbox/test_kata_publication.py tests/flows/e2e/test_code_agent_e2e.py::test_code_agent_project_tool`. Сверь `sandbox lock`, SHA-256 внутри Kata, транзитивные зависимости, повторную публикацию и два разных входа по одному ID. Проверь uv, npm, Cargo, Go, Maven, PHP, NuGet, офлайн-установку RubyGems, HTML для Ruby, число слов для Lua и ответ Wiki в запросе к MockLLM.
- **Git**. Запусти `uv run pytest tests/flows/e2e/test_code_agent_cheetah_e2e.py -n0 -m network --reruns 0`. Сверь SHA, файлы Documents, сохранённый `program_id`, данные Wikipedia в запросе к MockLLM, ответ FlowUI и событие завершения. Проверь `guest_language_enum` на обновлённой базе.
- **Конкурентность**. Проверь гонки в `tests/flows/integration/test_flow_publication.py`, порядок и параллельные вызовы в `test_code_sequence.py` и `test_map_node.py`. Таймаут 900 с на 100 последовательных шагов проверяет состояние и порядок. Сверь [нагрузочные серии](../../../../docs/research/sandbox/load.md) отдельно на границах HTTP, Flows и worker.
