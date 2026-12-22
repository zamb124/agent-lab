# Карта перевода imanloc → Платформа

Механизм источника переводится в механизм Платформы; своя копия механизма запрещена. Для механизма без строки сначала добавляется строка с нормой-владельцем, затем идёт срез; нормы нет — блокер `rule_change_required`.

`$T` — `/Users/viktor-shved/PycharmProjects/imanloc/apps/tracker`.

## Транспорт, ошибки, композиция

| imanloc | Платформа | Норма |
|---|---|---|
| `rpc_method` и `MethodSpec` (`$T/src/rpc/registry.py`), REST-фасад `$T/src/api/method_routes.py`, OpenRPC `$T/src/rpc/spec.py` | `op_<entity>_<verb>` в `WORKTRACKER_OPERATIONS` (`apps/worktracker/realtime/command_router.py`), REST-зеркало `apps/worktracker/api/`, тест тождества WS и REST `tests/realtime/test_worktracker_commands.py` | `architecture.mdc` § Операция op_* |
| `JsonRpcError` (`$T/contracts/src/tracker_contracts/jsonrpc.py`), коды `$T/contracts/src/tracker_contracts/rpc_errors.py` | `Platform*Error` (`core/errors/boundary.py`) в сервисе, `raise_*` в `op_*`, `error_code` в `platform:errors` ru и en | `architecture.mdc` § Ошибки границы |
| квитанции `Idempotency-Key` (`$T/src/rpc/receipts.py`) | `idempotency_key` в payload и квитанция `LaneCommit` (`run_in_lanes`); WS-команда дедуплицируется по `event_id` | `database.mdc` § Полосы |
| composition root `build_services` (`$T/src/composition.py`) | `WorktrackerDi` (`apps/worktracker/di.py`), сборка по типам конструктора | `architecture.mdc` § Service Kit DI |
| `CallContext`, `resolve_tenant` (`$T/src/rpc/context.py`) | `core.context.get_context()`, хелперы `core/request_scope.py` | `architecture.mdc` § Контекст запроса |
| `tenant_id` в каждом запросе | `company_id` из контекста, модель фильтрует сама | `database.mdc` § Канон |

## Данные и события

| imanloc | Платформа | Норма |
|---|---|---|
| `append_event` и `event_outbox` (`$T/src/services/mutation.py`) | `run_in_lanes` и `LaneCommit.events`; `publish_lane_run` после commit, `relay_lane_commits` догоняет потерянное | `database.mdc` § Полосы |
| `event_log` как история агрегата | append-only модель истории в `core/worktracker/models/` (семейство `append`) в транзакции полосы; `LaneCommit` истекает через `commit_retention_days` | `database.mdc` § Имена методов |
| номер задачи под блокировкой | `LaneScope.next_value` (`core/lanes/tx.py`) | `database.mdc` § Полосы |
| `tasks.version` и `expected_version` | поле версии `WorkItem`, `PlatformConflictError` → `raise_conflict` | `architecture.mdc` § Ошибки границы |
| SQL asyncpg в сервисах (`$T/src/services/`) | `@classmethod` модели через `cls.objects`; `execute_raw` — только tsvector и фасеты | `main.mdc` § Куда писать код |
| миграции Alembic `$T/migrations/versions/` | `uv run python -m scripts.db.migrate makemigrations --service worktracker`, цепочка `migrations/worktracker/` | `database.mdc` § Миграции |
| CloudEvents, Kafka, Redis Streams (`$T/src/transports/`) | `PlatformEvent` на `platform:events`, `register_platform_event` в `core/worktracker/events.py` | `events.mdc` § Канон |
| событие для правил (`$T/src/tasks/processors.py`) | `publish_domain_event` с `delivery=None` и триггер flows `platform_event` | `events.mdc` § Потребители |
| SSE-лента (`$T/src/api/events_stream.py`) | `publish_event_to_users` и `publish_event_to_company` → bus `realtime` → Centrifugo | `architecture.mdc` § WS request-reply |
| кеш конфигурации L1 и L2 (`$T/src/services/cache.py`) | без кеша; кеш при измеренной нагрузке — `RedisClient` с TTL | `database.mdc` § Redis |

## Время и фон

| imanloc | Платформа | Норма |
|---|---|---|
| таблица таймеров и тик (`$T/src/tasks/timers.py`) | расписание `one_time` через `SchedulerClient` (`core/clients/scheduler_client.py`) и обработчик `@platform_task` | `taskiq.mdc` § Scheduler |
| воркер трекера (`$T/worker.py`, `$T/src/tasks/`) | `declare_task`, `@platform_task`, `enqueue`; топология — `apps/worker_manifest/` | `taskiq.mdc` § Канон |
| рабочий календарь (`$T/src/domain/calendar.py`) | общий модуль `core/` вместе с рабочим временем витрины `apps/shop/services/hours.py` (`shop_open_state`): второй потребитель переносит код в core | `main.mdc` § Принципы |
| лизы шардов (`$T/src/tasks/leases.py`) | consumer group шины и полосы; своих лизов нет | `events.mdc` § Потребители |

## Права, люди, файлы, общение

| imanloc | Платформа | Норма |
|---|---|---|
| матрица прав `can_on` (`$T/src/domain/access.py`), роли очереди, deny | OpenFGA через `AuthzService`, тип `work_queue` в `core/authz/model.fga`, dual-write `WorkQueueAccessService` (`core/worktracker/access_service.py`) | `authorization.mdc` § Канон |
| `PermissionService` в UI (`$T/ui/src/core/permissions/permission-service.ts`) | проекция возможностей в ответе сервера, образец — `interaction_policy` у `WorkItem` | `worktracker.mdc` § Модель |
| справочник людей и оргструктура (`$T/src/services/directory.py`) | `core/identity`, участники компании — `op_team_members_list` (`core/identity/team_operations.py`), в UI — `<platform-user-chip>` | `ui_components.mdc` § Пользователь |
| агент `users.kind=agent`, вызовы агентов (`$T/src/services/agent_calls.py`) | flow-сотрудник `flow_employee_{flow_id}` в `UsersAssignment`, inbox сотрудника `EmployeeInboxService` | `flow_employee.mdc` § Интеграции |
| уведомления, аудитория, лента (`$T/src/services/notifications.py`, `$T/src/services/audience.py`) | `notify_user` (`core/websocket/publisher.py`) и offline push; лента в БД не хранится | `events.mdc` § Уведомления |
| треды и реакции комментариев (`$T/src/services/comments.py`) | обсуждение — Sync; внутренние заметки команды — `WorkItemComment` | `sync.mdc` § Инварианты |
| вложения (`$T/src/services/attachments.py`) | `FileRef`, chunked Files API | `files.mdc` § Инварианты |
| объекты внешних систем (`$T/src/services/objects.py`) | `WorkItemLink` на сущности владельцев (`core/worktracker/models/types.py`) | `worktracker.mdc` § Модель |
| приём из каналов (`$T/src/services/intake.py`) | триггеры flows `email`, `telegram`, `webhook`, `platform_event` и идемпотентный create | `flows.mdc` § Триггеры |
| правила и действия (`$T/src/services/rulesets.py`, `$T/src/services/trigger_exec.py`) | flows с триггером `platform_event` и builtin tools `apps/flows/tools/worktracker/` | `main.mdc` § Владельцы сущностей |
| секреты очереди в Vault | `apps/secrets`, ссылки `@var:` | `configuration.mdc` § Секреты и переменные |
| сид из `conf.json` (`$T/src/services/seed.py`) | метод сервиса `ensure_*`; `conf.json` хранит только отличия | `configuration.mdc` § Канон |

## UI

| imanloc | Платформа | Норма |
|---|---|---|
| `TrkPage` и `*-state.ts` (`$T/ui/src/core/element/trk-page.ts`) | `PlatformPage` и шесть фабрик: состояние в фабрике, страница рисует | `ui_factories.mdc` § Шесть фабрик |
| `createTrackerApi`, `RpcClient`, `HttpClient` (`$T/ui/src/core/api/`) | фабрика с `transport: 'ws'`, `wsTimeoutMs` и `restMirror` | `ui_factories.mdc` § Транспорт и restMirror |
| `SseFeed`, `DomainEventsFeed`, `CoalescedRefresher` | мерж push в фабрике (`extraReducer`) | `ui_factories.mdc` § Push и исходы команд |
| `$T/ui/src/core/i18n/labels.ts`, `$T/ui/src/core/errors/human-error.ts` | i18n `core/i18n/translations/ru/worktracker.json` и `en`, `formatPlatformError` | `frontend.mdc` § i18n |
| палитра `$T/ui/src/features/search/trk-command-palette.ts` | `<platform-command-palette>` | `ui_components.mdc` § Один компонент на задачу |
| `ShortcutManager` (`$T/ui/src/core/keyboard/shortcut-manager.ts`) | реестр хоткеев в core frontend — корень | `frontend.mdc` § Утилиты |
| markdown live preview на CodeMirror | `<platform-markdown-editor>` | `ui_components.mdc` § Один компонент на задачу |
| FLIP на Web Animations (`$T/ui/src/ui/dnd/flip.ts`) | примитив перестановки в motion-слое `core/frontend/static/lib/styles/shared/motion.styles.ts` — корень; JS-анимация по кадрам запрещена | `ui_components.mdc` § Motion |
| pointer-drag FSM (`$T/ui/src/ui/dnd/pointer-drag.ts`) | DnD — возможность `platform-work-item-board` в core; drag-сессия — только `this.useDomEvent` | `frontend.mdc` § Инварианты |
| `listOrVirtualize` (`$T/ui/src/ui/virtual-list.ts`) | `.motion-offscreen-contained`, курсорные ленты `createCursorList`, виртуализация в core kit — корень | `ui_factories.mdc` § Шесть фабрик |
| оптимистичный перенос с откатом (`$T/ui/src/features/board/board-state.ts`) | перенос с намерением: запись намерения в slice фабрики, маркер на карточке, возврат к подтверждённому месту с причиной по `*_failed` — корень в core; результат до исхода не переносится | `ui_factories.mdc` § Намерение и исход |
| `$T/ui/src/ui/tracker/trk-breadcrumbs.ts` | `<platform-breadcrumbs>` из slice `state.router` | `ui_components.mdc` § Sidebar |
| диалоги и подтверждения | `PlatformModal`, `PlatformFormModal`, `platformConfirm` | `ui_components.mdc` § Модалки |
| `$T/ui/src/ui/tracker/trk-field-input.ts` | `<platform-field>` | `ui_fields.mdc` § Инварианты |
| тема и токены `--trk-*` | `tokens.css` Платформы | `frontend.mdc` § Дизайн |
| тосты `$T/ui/src/core/notifications/notification-center.ts` | `this.toast(...)` и `<platform-notification-manager>` | `events.mdc` § Уведомления |
| embed `<tracker-embed>` | core `platform-work-item-*` в чужом SPA | `ui_components.mdc` § WorkItem в чужом UI |
| Vitest с фейковым API | unit reducer фабрик, WTR, UIKDS, e2e `tests/ui/e2e/` | `testing.mdc` § UI-тесты |

## Коллизии имён

| Смысл | Занято | Где | Имя в worktracker |
|---|---|---|---|
| задача, очередь | `task`, `task_id`, `queue_id`, голый `id` | A2A, runtime, TaskIQ | запрещены → `worktracker.mdc` § Запреты |
| процесс и статусы | `workflow`, `workflow_events`, `flow`, `flow_id` | flows и flows runtime | токен `work_` для статусов и переходов |
| навык | `skill`, `agent_skill_id` | агентские скилы | компетенция под своим токеном |
| шаблон | `template_id`, `template_key` | NetWorkle и шаблоны пространств | шаблон задачи с префиксом `work_item_` |
| календарь и расписание | `calendar`, `event_id` (`CalendarEvent`), `schedule_id`, `schedule_task_id` | почта и календарь, scheduler | рабочее время и таймеры SLA под своими именами |
| журнал | журнал фоновых задач NetWorkle — `NetworkleTask` | NetWorkle | история задачи с префиксом `work_item_` |
| участник | `participant` | звонки Sync | участник задачи с префиксом `work_item_` |
| статус исполнения | `task_state`, `terminal_task_state` | A2A и runtime | категория — `WorkItemState`, статус — статус очереди |
| кастомные поля | `data`, `attrs` | запрещены `main.mdc` | `attributes` |
| компания | `tenant_id`, `org_id`, `workspace_id` | запрещены `main.mdc` | `company_id` |
| пространство | `space_id`, `workspace_id` | запрещены `main.mdc` | `namespace` |

Новое имя проверяется `rg -n "\b<имя>\b" core apps` и фиксируется в `worktracker.mdc` § Модель до первого использования (`main.mdc` § Именование).
