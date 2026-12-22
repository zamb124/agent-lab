# Каталог возможностей

Источник — трекер imanloc: код `/Users/viktor-shved/PycharmProjects/imanloc/apps/tracker` (ниже `$T`), канон `/Users/viktor-shved/PycharmProjects/imanloc/.cursor/rules/tracker/tracker.mdc`, покрытие требований `$T/req-309-coverage.md`.

Коммит сверки: `b37a796a1`

## Как читать

- Запись: механика источника → источник → вердикт → наша форма → признак наличия.
- Вердикты:
  - `брать` — механика переносится целиком в нашей форме;
  - `брать ядро` — переносится ядро, обвязка источника отбрасывается (что именно — в записи);
  - `решение продукта` — ценность зависит от продукта, срез начинается с `AskQuestion`;
  - `не брать` — раздел «Не брать».
- Статус записи (`есть`, `частично`, `нет`, `не берём`) в каталоге не хранится: его вычисляет матрица на каждой итерации (`loop.md`, раздел «Матрица»). Запись с экраном получает `есть`, только когда экран проходит приёмку `ui-bar.md`.
- Наша форма — направление, а не готовое решение: имена и поля утверждаются в срезе по `main.mdc` § Именование и `translation-map.md`.
- Код записи (`FND-1`, `PRC-2`) — ссылка в плане и отчёте.

## Фундамент

### FND-1. Мутация задачи — одна транзакция

- **Механика.** Любое изменение задачи идёт через `append_event`: строка журнала с field-level `changes`, строки outbox на цели доставки и квитанция идемпотентности пишутся в одной транзакции; события одной задачи упорядочены (`shard_for`).
- **Источник.** `$T/src/services/mutation.py` (`append_event`, `insert_outbox_rows`, `ActorScope`), `$T/src/rpc/receipts.py` (`load_receipt`, `store_receipt`), `$T/src/domain/shards.py` (`shard_for`).
- **Вердикт.** `брать`.
- **Наша форма.** Мутация задачи — `run_in_lanes` (`core/lanes/tx.py`) на полосе задачи (`lane_id_for`): квитанция `idempotency_key`, упорядоченный outbox `LaneCommit.events`, сериализация мутаций одной задачи, публикация после commit (`publish_lane_run`). Корень — алиас `worktracker` в `LANE_DATABASES` (`core/lanes/databases.py`). Норма — `database.mdc` § Полосы. Смена пути записи существующих команд — `AskQuestion`.
- **Признак наличия.** `LANE_DATABASES` содержит `worktracker`; мутации `WorkItem` идут через `run_in_lanes`.

### FND-2. История изменений задачи

- **Механика.** Append-only журнал агрегата: тип события, актор, field-level `changes` (`diff_task`), `causation_id`, `root_event_id`, `depth`, `request_id`; у каждого типа события есть бизнес-заголовок.
- **Источник.** `$T/migrations/versions/001_infra.py` (`event_log`), `$T/src/domain/changes.py` (`diff_task`), `$T/src/services/journal.py`.
- **Вердикт.** `брать`.
- **Наша форма.** Append-only модель истории задачи в `core/worktracker/models/` (семейство `append` → `database.mdc` § Имена методов), запись в той же транзакции полосы, что и мутация; причинность — `meta.causation_id` и `meta.correlation_id` `PlatformEvent` (`events.mdc` § Канон). `LaneCommit` историей не служит: он истекает через `commit_retention_days` (`expire_lane_commits`).
- **Признак наличия.** Модель истории задачи, лента истории в карточке, тест «каждая мутация пишет строку истории».

### FND-3. Журнал очереди и задачи

- **Механика.** `JournalService` — проекция на чтении: события задач, прогоны правил и вызовы агентов одной лентой; бизнес-заголовок, категория, исход; технические детали — только под правом управления автоматикой; keyset-пагинация, цепочки причин деревом.
- **Источник.** `$T/src/services/journal.py` (`JournalService`), `$T/migrations/versions/035_journal_explain.py`, `$T/ui/src/features/journal/journal-feed.ts`, `$T/ui/src/ui/tracker/trk-explain-tree.ts`; канон источника, раздел 18.
- **Вердикт.** `брать ядро`: прогоны правил и вызовы агентов как свои таблицы не берутся.
- **Наша форма.** Лента `CursorPage` поверх истории задачи (FND-2) по задаче и по очереди; прогоны автоматизаций — ссылки на trace flows (`<platform-trace-viewer>`); технические детали — по FGA `can_admin` очереди.
- **Признак наличия.** Команда ленты журнала очереди, экран журнала, вкладка истории в карточке.

### FND-4. Версия задачи и конфликт правки

- **Механика.** `tasks.version`; мутация несёт `expected_version`, расхождение — конфликт с текущей версией; карточка показывает баннер конфликта вместо тихой перезаписи.
- **Источник.** `$T/src/services/tasks.py` (`_check_version`), `$T/ui/src/features/tasks/task-page/panels.ts`, `$T/ui/src/features/tasks/task-state.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** Поле версии `WorkItem`, инкремент в полосе (FND-1); правка несёт ожидаемую версию; расхождение — `PlatformConflictError` → `raise_conflict` с текущей версией в `error_params` (`architecture.mdc` § Ошибки границы); баннер конфликта в карточке.
- **Признак наличия.** Поле версии в `WorkItem`, тест конфликта, баннер в карточке.

### FND-5. Человеческий ключ задачи

- **Механика.** Номер задачи в очереди и ключ вида `QUEUE-123`; поиск задачи по ключу, алиасу, uuid и `external_id`; палитра открывает задачу по ключу.
- **Источник.** `$T/src/services/tasks.py`, `$T/ui/src/features/search/palette-model.ts` (`taskKeyFromQuery`).
- **Вердикт.** `брать`.
- **Наша форма.** Gap-free последовательность `LaneScope.next_value` (`core/lanes/tx.py`); ключ — поле `WorkItem`; область нумерации (очередь, пространство, компания) и имя поля — `AskQuestion`; ключ в палитре (UI-1), упоминаниях (PPL-4) и builtin tools.
- **Признак наличия.** Поле ключа в `WorkItem`, поиск задачи по ключу.

### FND-6. Курсорные ленты

- **Механика.** Inbox, ленты и журнал — один keyset-запрос под видимостью, `has_more` через `limit + 1`.
- **Источник.** `$T/src/services/inbox.py`.
- **Вердикт.** `брать`.
- **Наша форма.** `CursorPage` (`core/pagination.py`), `encode_cursor` и `decode_cursor`; UI — `createCursorList`. Норма — `architecture.mdc` § Пагинация.
- **Признак наличия.** Ленты задач отвечают `CursorPage[WorkItem]`; `createCursorList` в `apps/worktracker/ui`.

### FND-7. Мягкое удаление задачи

- **Механика.** `deleted_at`: задача скрыта из выборок и восстанавливается.
- **Источник.** `$T/migrations/versions/002_domain.py` (`tasks.deleted_at`).
- **Вердикт.** `решение продукта`.
- **Наша форма.** Семейства `soft_delete_<scope>` и `alive_<entity>` (`database.mdc` § Имена методов); команда удаления и восстановления задачи.
- **Признак наличия.** Публичная команда удаления задачи, фильтр живых строк в лентах.

## Процесс

### PRC-1. Статусы очереди поверх категорий

- **Механика.** Workflow очереди — граф статусов (`category` new, in_progress, resolved, done, paused; `is_initial`, `is_terminal`, `system_kind`) и переходов; `validate_workflow` проверяет один initial, наличие terminal и достижимость; `workflow_put` пишет новую версию, задача держит свою версию.
- **Источник.** `$T/src/domain/workflow.py` (`validate_workflow`), `$T/src/services/queues.py` (`workflow_put`), `$T/migrations/versions/004_workflow_versions.py`.
- **Вердикт.** `брать ядро`: `post_actions` перехода не берутся — автоматизации во flows (AI-2).
- **Наша форма.** Пользовательские статусы очереди, каждый отображён на категорию `WorkItemState`: агенты, HITL (`worktracker/work_item/completed`) и NetWorkle работают со стабильной категорией, люди — со своими статусами; колонки доски — статусы; набор статусов версионируется. В чужом UI цвет и смысл — по категории `WorkItem.state` (`ui_components.mdc` § WorkItem в чужом UI).
- **Признак наличия.** Модель статусов очереди, команды их правки, статус у `WorkItem`, тест валидации графа.

### PRC-2. Переходы с guard и экраном

- **Механика.** Переход: из какого статуса в какой, `guard` — предикат (VIEW-1), `screen` — обязательные и опциональные поля, `applies_to_types`; диалог перехода показывает экран; доска принимает drop только в легальные колонки.
- **Источник.** `$T/src/domain/workflow.py`, `$T/src/services/tasks.py` (`transition`), `$T/ui/src/ui/tracker/trk-transition-dialog.ts`, `$T/ui/src/features/board/board-model.ts` (`allowedDropTargets`).
- **Вердикт.** `брать`.
- **Наша форма.** Переходы в наборе статусов очереди; `move` проверяет переход, guard и экран; нарушение — `raise_invalid` с полями экрана; `platform-work-item-board` подсвечивает легальные колонки.
- **Признак наличия.** Проверка перехода в сервисе, тест запрета нелегального перехода, диалог экрана перехода.

### PRC-3. Ожидание и закрепление

- **Механика.** У paused-статуса `waiting.timeout_minutes` и `return_key`: по таймауту задача возвращается в статус, без `return_key` — только событие истечения; `park` закрепляет задачу за исполнителем до смены статуса.
- **Источник.** `$T/src/domain/workflow.py` (`WorkflowWaitingInput`), `$T/src/tasks/timers.py`, `$T/migrations/versions/018_waiting_park.py`.
- **Вердикт.** `брать`.
- **Наша форма.** Таймер — расписание `one_time` scheduler через `SchedulerClient` (`core/clients/scheduler_client.py`) с обработчиком `@platform_task` → `taskiq.mdc` § Scheduler; исполнитель таймера (воркер worktracker или очередь `idle`) — развилка корня, `AskQuestion`; истечение — push для flows-триггеров.
- **Признак наличия.** Ожидание у статуса, обработчик таймера, тест возврата по таймауту.

### PRC-4. Типы задач очереди и переклассификация

- **Механика.** Тип задачи: workflow, резолюции, обязательные поля, `require_description`, `required_skills`, `object_requirements`; «без типа» — состояние под политикой очереди; `reclassify` с `confirm=False` — превью (новый статус, поля, лишние поля, эффект SLA) без мутации, с `confirm=True` — атомарная запись.
- **Источник.** `$T/src/domain/classification.py` (`validate_classification_policy`), `$T/src/services/tasks.py` (`reclassify`), `$T/migrations/versions/017_reclassify_policy.py`, `$T/migrations/versions/033_classification_policy.py`.
- **Вердикт.** `брать`.
- **Наша форма.** Тип задачи очереди — отдельная сущность от системного `WorkItemKind`; превью — команда без мутации; классифицирует человек или flow-сотрудник через builtin tool (AI-1).
- **Признак наличия.** Модель типов очереди, команды превью и переклассификации, tool классификации.

### PRC-5. Шаблоны задач

- **Механика.** Шаблон под типом: дефолты полей, исполнителя, участников и навыков; жизненный цикл draft → active → archived; задача хранит ссылку на шаблон и его версию; клонирование шаблона.
- **Источник.** `$T/src/services/queues.py` (`template_put`, `template_clone`, `template_list`), `$T/migrations/versions/016_template_lifecycle.py`.
- **Вердикт.** `брать`.
- **Наша форма.** Шаблон задачи очереди (имя — `translation-map.md`, раздел «Коллизии имён»); create по шаблону; агент создаёт задачу из шаблона через builtin tool.
- **Признак наличия.** Модель шаблонов, create по шаблону, tool.

### PRC-6. Кастомные поля очереди

- **Механика.** Определение поля: тип, валидаторы, pii, группа-вкладка, порядок, обязательное описание-подсказка; значения — JSONB `tasks.fields` плюс EAV `task_field_values` для SQL-фильтров.
- **Источник.** `$T/src/domain/fields.py`, `$T/migrations/versions/009_field_description.py`, `$T/migrations/versions/021_field_group_require_desc.py`.
- **Вердикт.** `брать ядро`: EAV не берётся.
- **Наша форма.** Схема полей очереди; значения — JSONB `attributes` у `WorkItem` (`main.mdc` § Именование), фильтр — JSONB-путь в SQL фильтра (VIEW-1); редактор схемы — `<platform-schema-editor>`, ввод значений — `<platform-field>` (`ui_fields.mdc`). Граница с `variables` (`VariableMap`) — `AskQuestion`.
- **Признак наличия.** Схема полей у очереди, валидация `attributes` в сервисе, фильтр по полю.

### PRC-7. Резолюции и причины переназначения

- **Механика.** Резолюции типа `{key, name, statuses}` — только для терминальных статусов; справочник причин переназначения очереди, причина обязательна при смене исполнителя.
- **Источник.** `$T/migrations/versions/015_resolution_specs.py`, `$T/migrations/versions/019_reassign_reason.py`.
- **Вердикт.** `брать ядро`.
- **Наша форма.** Код резолюции в `WorkItemResolution` рядом с `text` и `files`; причина переназначения — поле команды назначения и строка истории (FND-2).
- **Признак наличия.** Код резолюции в модели, причина в истории.

### PRC-8. Связи и зависимости

- **Механика.** `task_links` relates, depends, duplicates; иерархия `parent_id`; проверка цикла зависимостей.
- **Источник.** `$T/migrations/versions/002_domain.py` (`task_links`), `$T/ui/src/features/gantt/gantt-model.ts`, `$T/ui/src/features/tasks/task-page/links.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** `WorkItemToWorkItemLink` (`core/worktracker/models/types.py`) с `relation`; дубль как отношение — `AskQuestion`; проверка цикла в сервисе; редактор связей в карточке с обратными ссылками.
- **Признак наличия.** Проверка цикла в сервисе, редактор связей в карточке.

### PRC-9. Чек-лист в описании

- **Механика.** `- [ ]` и `- [x]` в markdown кликабельны в редакторе и в просмотре; отдельной вкладки чек-листа нет (канон источника, раздел 14.6).
- **Источник.** Канон источника, раздел 14.6.
- **Вердикт.** `брать`.
- **Наша форма.** `<platform-markdown-editor>` (`ui_components.mdc` § Один компонент на задачу); недостающее — расширение core-компонента; прогресс чек-листа на карточке и строке задачи.
- **Признак наличия.** Прогресс чек-листа на `platform-work-item-row` и в карточке.

## Фильтры и представления

### VIEW-1. Язык фильтра задач

- **Механика.** `Predicate`: and, or, not, always и листья field, actor, status, issue_type, depends, sla, objects; два вычислителя — в памяти (`evaluate`) и SQL (`compile_filter`); событийный предикат в SQL — `PredicateNotSqlableError`; `explain` строит дерево без short-circuit с ожидаемым и фактическим на листьях.
- **Источник.** `$T/src/domain/rules.py` (`evaluate`, `explain`, `explain_rules`), `$T/src/domain/rules_sql.py` (`compile_filter`, `PredicateNotSqlableError`), `$T/ui/src/ui/tracker/predicate-model.ts` (`buildPredicate`).
- **Вердикт.** `брать ядро`: действия правил не берутся.
- **Наша форма.** Один типизированный фильтр задач для видов, доски, поиска, guard переходов и политик SLA; SQL — `@classmethod` модели (`database.mdc` § Канон); корень — сначала проверка расширения `core/events/payload_filter_fields.py` (`derive_filter_fields`), второй язык предикатов не заводится.
- **Признак наличия.** Модель фильтра, SQL-компиляция в `WorkItem`, тест «вычисление в памяти совпадает с SQL».

### VIEW-2. Сохранённые виды

- **Механика.** `saved_views` с тем же SQL-фильтром; вкладки видов в очереди; папки избранного `user_task_folders`.
- **Источник.** `$T/src/services/views.py` (`ViewService`), `$T/ui/src/features/views/view-page.ts`, `$T/ui/src/ui/tracker/trk-view-tabs.ts`.
- **Вердикт.** `брать`; папки — `решение продукта`.
- **Наша форма.** Вид — фильтр (VIEW-1), колонки и сортировка; личный или общий для очереди, права — OpenFGA (`authorization.mdc` § Канон).
- **Признак наличия.** Модель видов, команды правки, вкладки видов в UI.

### VIEW-3. Вкладки inbox

- **Механика.** new, mine, waiting, overdue, approvals, unclassified — один keyset-запрос и условие вкладки; скрытие очереди не прячет mine и approvals; счётчики вкладок.
- **Источник.** `$T/src/services/inbox.py`, `$T/migrations/versions/036_user_queue_prefs.py`, `$T/ui/src/features/operator/operator-state.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** Вкладка — предустановленный фильтр (VIEW-1) и `CursorPage`; счётчики — `count_for_<scope>`; скрытие очереди — личная настройка.
- **Признак наличия.** Команда inbox с вкладкой, счётчики вкладок, вкладки на `apps/worktracker/ui/pages/inbox-page.ts`.

### VIEW-4. Сводка «мои»

- **Механика.** `MySummaryService` — один проход агрегатов: KPI, дедлайны, согласования, очереди, команда; дашборд виджетами.
- **Источник.** `$T/src/services/my.py` (`MySummaryService`), `$T/ui/src/features/my/my-dashboard.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** Расширение `mine_summary` (`WorkItemService`) одним запросом; виджеты на экране «мои».
- **Признак наличия.** Поля сводки, виджеты на `apps/worktracker/ui/pages/my-tasks-page.ts`.

### VIEW-5. Полнотекстовый поиск и фасеты

- **Механика.** `search_tsv`; фасеты (очередь, статус, тип, приоритет, исполнитель, метка, срок, зависимости) собираются в предикат; экспорт CSV и JSONL.
- **Источник.** `$T/ui/src/features/search/search-state.ts`, `$T/ui/src/features/search/search-page.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** Generated `tsvector` и GIN в миграции (`database.mdc` § Миграции), запрос — `execute_raw` в `@classmethod` `WorkItem`; фасеты UI — `createFacets`; экспорт — файл через Files (`files.mdc`). `apps/search` — веб-индекс, задачи туда не кладутся.
- **Признак наличия.** Колонка `tsvector`, команда поиска, экран поиска.

### VIEW-6. Массовые операции

- **Механика.** Мультивыбор, массовое назначение и переход по пересечению доступных переходов, плавающая панель действий.
- **Источник.** `$T/ui/src/features/search/search-page.ts`, `$T/ui/src/ui/tracker/trk-transition-dialog.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** Команда массовой операции с `idempotency_key`, каждая задача — своя полоса (FND-1); ответ — исход по каждой задаче; builtin tool.
- **Признак наличия.** Команда массовой операции, панель мультивыбора, tool.

### VIEW-7. Импорт и экспорт

- **Механика.** Импорт CSV, JSON, JSONL с превью разбора; идемпотентность по `external_id`.
- **Источник.** `$T/ui/src/features/queues/import-parse.ts`, `$T/ui/src/ui/tracker/trk-task-import.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** Файл — chunked Files API (`file_id`), разбор и создание — TaskIQ (`enqueue`), идемпотентный create по внешнему ключу (INT-1).
- **Признак наличия.** Команда импорта, задача TaskIQ, экран импорта.

### VIEW-8. Доска

- **Механика.** Колонки из статусов, включая пустые; позиции карточек — плотные ранги `1024·i`; WIP, скрытые колонки, swimlanes, quick-add, мультивыбор, фильтр доски; drop только в легальные колонки, перенос с намерением (карточка в месте drop с маркером «Переносится…», при отказе — FLIP-возврат на последнее подтверждённое место с объяснением), клавиатурный перенос стрелками.
- **Источник.** `$T/src/services/views.py`, `$T/ui/src/features/board/board-model.ts` (`allowedDropTargets`), `$T/ui/src/features/board/board-state.ts`, `$T/ui/src/ui/dnd/pointer-drag.ts`, `$T/ui/src/ui/dnd/flip.ts`.
- **Вердикт.** `брать`; шаринг досок как свой контур не берётся.
- **Наша форма.** `Board` и `platform-work-item-board` (core), страница `apps/worktracker/ui/pages/board-page.ts`; ранг позиции — в модели; запись намерения и возврат к подтверждённому — в фабрике (`ui_factories.mdc` § Намерение и исход); доступ к доске — OpenFGA.
- **Признак наличия.** Ранг позиции, WIP, swimlanes, клавиатурный перенос, маркер намерения на карточке, возврат с объяснением при отказе.

### VIEW-9. Гант

- **Механика.** Шкала с зумом, иерархия и свёртка, незапланированные задачи, зависимости с проверкой цикла, критический путь, drag и resize с версией и намерением (маркер до исхода, возврат к подтверждённому при отказе), создание задачи выделением диапазона.
- **Источник.** `$T/ui/src/features/gantt/gantt-model.ts`, `$T/ui/src/features/gantt/gantt-state.ts`, `$T/ui/src/features/gantt/trk-quick-create.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** Поле начала работ у `WorkItem` рядом с `due_date` — `AskQuestion`; экран Ганта в `apps/worktracker/ui`; компонент — в core kit, когда он нужен вне worktracker.
- **Признак наличия.** Поле начала работ, экран Ганта.

### VIEW-10. Аналитика и время в статусах

- **Механика.** Счётчики очереди (всего, открыто, просрочено), доли статусов, состояния SLA; `task_spans` — интервалы в статусе, у исполнителя, в ожидании, на паузе SLA, на согласовании — база cycle time.
- **Источник.** `$T/src/services/analytics.py`, `$T/src/domain/models.py` (`SpanKind`), `$T/ui/src/features/analytics/analytics-page.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** Агрегаты — `count_for_<scope>` моделей; интервалы — проекция истории (FND-2); графики — `<platform-echarts-host>`; вопросы аналитики Lara закрывает через tools (AI-3).
- **Признак наличия.** Команда аналитики очереди, экран аналитики.

## Раздача и время

### ROUT-1. Взять следующую задачу

- **Механика.** `claim_next` — атомарный захват `FOR UPDATE SKIP LOCKED`, порядок приоритет → срок → создание, жёсткий фильтр навыков, область линий.
- **Источник.** `$T/src/services/tasks.py` (`claim_next`).
- **Вердикт.** `брать`.
- **Наша форма.** `@classmethod` `WorkItem` с `SKIP LOCKED`, метод сервиса и команда; тот же путь у flow-сотрудника через builtin tool (AI-1).
- **Признак наличия.** Команда, tool, тест конкурентного захвата без дублей.

### ROUT-2. Компетенции

- **Механика.** Навык не даёт прав; требования объединяются слоями (тип, шаблон, create, правило), уровень — максимум; уровни 1–5 только в области очереди; `claim_next` фильтрует жёстко, явное назначение пишет мягкие `skill_gaps`.
- **Источник.** `$T/src/domain/skills.py` (`merge_skill_requirements`, `skill_gaps`), `$T/migrations/versions/030_queue_user_skills.py`.
- **Вердикт.** `брать ядро`.
- **Наша форма.** Компетенции участника очереди — люди и flow-сотрудники наравне; имя — `translation-map.md`, раздел «Коллизии имён»; права — только OpenFGA.
- **Признак наличия.** Модель компетенций, фильтр в захвате, пробелы компетенций в ответе назначения.

### ROUT-3. Стратегии назначения и видимое решение

- **Механика.** round_robin, least_loaded, skill_match; `AssignDecision` хранит пул кандидатов и причину отсева каждого (inactive, no_role, unavailable, skill_gap).
- **Источник.** `$T/src/services/trigger_exec.py` (`AssignDecision`, `TriggerExecutor`).
- **Вердикт.** `брать ядро`: линии как отдельная сущность — `решение продукта`.
- **Наша форма.** Стратегия автоназначения очереди в сервисе; решение (пул и причины) — строка истории задачи (FND-2).
- **Признак наличия.** Стратегия у очереди, решение в истории.

### ROUT-4. Доступность и замещение

- **Механика.** Отсутствие пользователя и заместитель фильтруют раздачу, а не авторизацию.
- **Источник.** `$T/src/services/directory.py` (`availability_put`, `availability_list`).
- **Вердикт.** `решение продукта`.
- **Наша форма.** Владелец идентичности — `core/identity`; второй справочник людей в worktracker не заводится.
- **Признак наличия.** Учёт отсутствия в стратегиях назначения.

### ROUT-5. SLA

- **Механика.** Политика по предикату (`applies_when`), цели в рабочих минутах по календарю (окна по дням, праздники, часовой пояс); честная пауза — остаток замораживается, на выходе дедлайн пересчитывается; риск по `warn_pct`; эскалация шагами на таймерах.
- **Источник.** `$T/src/domain/calendar.py` (`BusinessCalendar`, `add_work_minutes`, `work_minutes_between`), `$T/src/services/sla.py` (`SlaService`), `$T/src/tasks/timers.py` (`timers_tick`).
- **Вердикт.** `брать`.
- **Наша форма.** Политика SLA очереди с фильтром (VIEW-1); рабочее время — корень: общий модуль `core/` вместе с рабочим временем витрины `apps/shop/services/hours.py` (`shop_open_state`), второй потребитель переносит код в core (`main.mdc` § Принципы); `core/calendar` — Google и CalDAV, не рабочее время; таймеры — scheduler `one_time` (`taskiq.mdc` § Scheduler); эскалация — действие сервиса и push для flows; живой таймер (UI-5).
- **Признак наличия.** Модель политики и состояния SLA, обработчик таймера, тест честной паузы.

### ROUT-6. История срока

- **Механика.** `deadline_changes` — кто, когда и почему сдвинул срок.
- **Источник.** `$T/migrations/versions/002_domain.py` (`deadline_changes`).
- **Вердикт.** `брать` через FND-2.
- **Наша форма.** Строка истории задачи; причина — поле команды изменения срока.
- **Признак наличия.** Причина сдвига срока в истории.

## Люди и коммуникация

### PPL-1. Наблюдатели и аудитория уведомлений

- **Механика.** Подписчики задачи; аудитория события — пользователь, подписчики, роли задачи; шаблоны уведомлений; личное отключение типов; лента уведомлений в PG.
- **Источник.** `$T/src/services/audience.py` (`resolve_audience`), `$T/src/services/notifications.py` (`PgNotificationStore`).
- **Вердикт.** `брать ядро`: лента в БД не берётся (`events.mdc` § Уведомления).
- **Наша форма.** Наблюдатели у `WorkItem`; аудитория — метод сервиса; доставка — `notify_user` (`core/websocket/publisher.py`).
- **Признак наличия.** Поле наблюдателей, команды подписки и отписки, уведомление наблюдателям.

### PPL-2. Участники и согласования

- **Механика.** Участник с ролью задачи (approver, customer, reporter) и статусом; вкладка согласований; approve и reject.
- **Источник.** `$T/src/services/tasks.py` (`task_participants`), `$T/ui/src/features/mentor/mentor-page.ts`.
- **Вердикт.** `решение продукта`.
- **Наша форма.** Участник с ролью в OpenFGA или дочерний `WorkItem` согласования; согласующим может быть flow-сотрудник.
- **Признак наличия.** Модель участия, вкладка согласований.

### PPL-3. Заметки: правка и аннулирование

- **Механика.** Аннулирование вместо удаления, ревизия правки, resolve треда, типы замечаний, шаблоны ответов.
- **Источник.** `$T/src/services/comments.py`, `$T/migrations/versions/022_comment_type_hierarchy.py`.
- **Вердикт.** `брать ядро`: треды, реакции и шаблоны ответов — Sync (`sync.mdc` § Инварианты).
- **Наша форма.** `WorkItemComment` — внутренние заметки команды с правкой и аннулированием; след правки — история (FND-2).
- **Признак наличия.** Команды правки и аннулирования заметки.

### PPL-4. Упоминания

- **Механика.** `@user`, `@agent`, `@team`, `@task`, `@object` с обратными ссылками и подсказкой в редакторе.
- **Источник.** `$T/src/domain/mentions.py` (`parse_mentions`), `$T/ui/src/core/mentions/mention-service.ts`.
- **Вердикт.** `брать ядро` через core.
- **Наша форма.** Один механизм упоминаний платформы (корень): `@` в `<platform-markdown-editor>`, `platform_mention` wiki, токен `[@Имя](entity:UUID)` NetWorkle и упоминания Sync сводятся к нему; задача упоминается по ключу (FND-5); упомянутый получает `notify_user`.
- **Признак наличия.** Разбор упоминаний в описании и заметках, уведомление упомянутым.

## Интеграции и агенты

### INT-1. Идемпотентный create по внешнему ключу

- **Механика.** Приём из каналов: дедупликация `(channel, external_message_id)`, явный маппинг канала на очередь, повтор нефинальных состояний; create идемпотентен по `external_id`.
- **Источник.** `$T/src/services/intake.py` (`IntakeService`), `$T/src/tasks/intake_fallback.py`.
- **Вердикт.** `брать ядро`: подсистема intake не берётся — каналы во flows (AI-4).
- **Наша форма.** Create с внешним ключом идемпотентен (`idempotency_key`, FND-1); builtin tool create принимает внешний ключ.
- **Признак наличия.** Внешний ключ у create, тест повторного create.

### INT-2. Агент следит за задачей

- **Механика.** Вызов агента вида `watch`: агент-исполнитель реагирует на события своей задачи; одна сессия на задачу (`context_id`), `dedup_key`.
- **Источник.** `$T/src/services/agent_watch.py`, `$T/src/services/agent_calls.py`.
- **Вердикт.** `брать`.
- **Наша форма.** `EmployeeInboxService` (`apps/flows/src/services/employee_inbox_service.py`) держит сессию задачи; события `comment_created` и `updated` назначенной задачи маршрутизируются в inbox сотрудника consumer group `flows` (`flow_employee.mdc` § Интеграции).
- **Признак наличия.** Маршрут событий задачи в inbox сотрудника, тест пробуждения по заметке.

### INT-3. Превью связей с плоскими возможностями

- **Механика.** `ObjectHandler`: `resolve`, `download`, `action`; возможности плоскими ключами `refresh`, `download`, `action:<key>`; UI без веток под внешнюю систему.
- **Источник.** `$T/src/object_handlers/base.py` (`ObjectHandler`), `$T/ui/src/ui/tracker/trk-object-action-dialog.ts`.
- **Вердикт.** `брать ядро`: хендлер Symphony не берётся.
- **Наша форма.** Превью `WorkItemLink` через модели и клиенты владельцев; действия по связи — плоский список возможностей в ответе.
- **Признак наличия.** Превью каждого вида связи в карточке.

## UI-паттерны

Записи ниже — механики источника, которые входят в планку UI (`ui-bar.md`); планка шире источника и обязательна для каждого экрана, даже когда у imanloc такой механики нет.

### UI-1. Палитра команд

- **Механика.** Fuzzy-модель с бонусами за подряд идущие символы и границу слова, секции, циклические стрелки; запрос вида `QUEUE-123` добавляет «Открыть задачу»; команды перехода, создания, смены статуса, назначения и захвата.
- **Источник.** `$T/ui/src/features/search/palette-model.ts` (`taskKeyFromQuery`), `$T/ui/src/features/search/trk-command-palette.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** `<platform-command-palette>` (core) и команды worktracker; прыжок по ключу (FND-5).
- **Признак наличия.** Команды worktracker в палитре.

### UI-2. Хоткеи

- **Механика.** `ShortcutManager`: `mod` — Ctrl или Meta, игнор в полях ввода через `composedPath` (shadow DOM), справка `?`; `f` — фильтры, `c` — заметка, `e` — правка.
- **Источник.** `$T/ui/src/core/keyboard/shortcut-manager.ts` (`ShortcutManager`), `$T/ui/src/core/events/event-contract.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** Реестр хоткеев — корень в core frontend; действия — через EventBus.
- **Признак наличия.** Реестр хоткеев в core, хоткеи worktracker, справка.

### UI-3. Push как инвалидация с окном слияния

- **Механика.** Событие не патчит список, а запускает refetch; `CoalescedRefresher` схлопывает пачку событий в окне 300 мс.
- **Источник.** `$T/ui/src/core/events/coalesced-refresher.ts` (`CoalescedRefresher`).
- **Вердикт.** `брать ядро`.
- **Наша форма.** Мерж push в фабрике (`ui_factories.mdc` § Push и исходы команд); окно слияния — только там, где мерж невозможен и нужен refetch.
- **Признак наличия.** Пачка push не порождает шторм запросов (`?platform_devtools=1`).

### UI-4. Реестр типов полей и редактор фильтра

- **Механика.** Тип поля → иконка, редактор, ячейка, операторы фильтра; дерево фильтра — один редактор для фильтров доски, guard и правил.
- **Источник.** `$T/ui/src/ui/tracker/field-registry.ts`, `$T/ui/src/ui/tracker/trk-predicate-editor.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** `<platform-field>` (`ui_fields.mdc`) и редактор фильтра в core kit (корень); операторы — из модели фильтра (VIEW-1).
- **Признак наличия.** Редактор фильтра в core kit, его используют виды и доска.

### UI-5. Живой таймер SLA

- **Механика.** Секундный тик у running, «+» у просрочки, застывший остаток на паузе, время выполнения у met; секция SLA первой в карточке.
- **Источник.** `$T/ui/src/ui/tracker/trk-sla-timer.ts`.
- **Вердикт.** `брать` вместе с ROUT-5.
- **Наша форма.** Компонент таймера с очисткой тика в `disconnectedCallback`; подписи — i18n.
- **Признак наличия.** Таймер SLA в карточке и строке задачи.

### UI-6. Состояния экрана

- **Механика.** loading со skeleton, empty с действием, error с `request_id`, forbidden, stale и reconnecting, conflict с черновиком.
- **Источник.** Канон источника, раздел 14.6.
- **Вердикт.** `брать`.
- **Наша форма.** Состояния core kit и `formatPlatformError`; конфликт — FND-4.
- **Признак наличия.** Каждое состояние на экранах worktracker.

### UI-7. Проверка сырых значений в DOM

- **Механика.** `expectNoRawLeaks` обходит shadow DOM и падает на UUID, ISO-датах, кодах событий, `undefined`, `null`, `NaN`, `[object Object]`.
- **Источник.** `$T/ui/src/test/no-raw-leaks.ts` (`expectNoRawLeaks`).
- **Вердикт.** `брать`.
- **Наша форма.** Хелпер UI-тестов в core и подключение в тесты экранов worktracker; детектор — скил `frontend-engineer`, режим `gate`.
- **Признак наличия.** Хелпер и его вызов в тестах экранов worktracker.

### UI-8. Покрытие команд экраном

- **Механика.** Каждая RPC-команда вызывается из UI или записана машинной с причиной.
- **Источник.** `$T/ui/src/core/api/rpc-coverage.ts`.
- **Вердикт.** `брать`.
- **Наша форма.** Проверка рядом с `scripts/gates/backend/command_rest_mirror.py`: каждая команда `WORKTRACKER_OPERATIONS` имеет UI-фабрику или явную пометку машинной; строка гейта в `scripts/gates/registry.py`.
- **Признак наличия.** Гейт в `scripts/gates/registry.py`.

### UI-9. Виртуализация длинных списков

- **Механика.** `listOrVirtualize`: до 100 строк обычный рендер, дальше `@lit-labs/virtualizer`; таблица на CSS grid.
- **Источник.** `$T/ui/src/ui/virtual-list.ts` (`listOrVirtualize`), `$T/ui/src/ui/tracker/trk-vtable.ts`.
- **Вердикт.** `брать ядро`.
- **Наша форма.** Корень в core kit; новая npm-зависимость — `AskQuestion`; ленты — `createCursorList`.
- **Признак наличия.** Виртуализированный список в core kit и на экранах worktracker.

## Сверх источника

Возможности, которых у imanloc нет: Платформа даёт их из коробки через своих владельцев.

### AI-1. Агент — полноценный исполнитель

- **Суть.** Агент берёт задачу из очереди (ROUT-1), имеет компетенции (ROUT-2), следит за задачей (INT-2), классифицирует (PRC-4), закрывает задачу с резолюцией и файлами.
- **Форма.** Flow-сотрудник `flow_employee_{flow_id}` в `UsersAssignment` (`flow_employee.mdc`), builtin tools `apps/flows/tools/worktracker/`, агентские скилы `apps/flows/bundles/_seed/agent_skills/`.
- **Признак наличия.** Tool на каждую команду из списка, сценарий агента в тестах `tests/worktracker/integration/`.

### AI-2. Автоматизации очереди — flows

- **Суть.** Раздел настроек очереди показывает flows с триггером `platform_event` на `worktracker/work_item/*` с фильтром по очереди, создаёт flow из шаблона, открывает trace прогона. Своего движка правил нет.
- **Форма.** `apps/flows/src/triggers/handlers/platform_event.py`, `filter_fields` событий (`events.mdc` § Потребители); payload событий задачи несёт leaf-поля очереди, статуса, категории, приоритета и типа.
- **Признак наличия.** Leaf-поля в payload `worktracker/work_item/*`, раздел автоматизаций очереди.

### AI-3. Lara — копилот трекера

- **Суть.** Контекст задачи и очереди в ответах Lara, фильтр и вид из естественного языка, сводка истории задачи, «что горит» по SLA.
- **Форма.** Контекст экрана — компактные id из `buildWorktrackerAssistantContext` (`apps/worktracker/ui/_helpers/platform-assistant-context.ts`); тело, история и SLA задачи — через builtin tools и агентские скилы (`frontend.mdc` § Lara); новый источник `core/llm_context/sources.py` — только развилкой по `ai_models.mdc` § Контекстный слой.
- **Признак наличия.** Tools истории задачи и «фильтр из текста», строки в агентских скилах worktracker.

### AI-4. Задача из любого канала

- **Суть.** Сообщение Sync, письмо, Telegram и webhook становятся задачей через flows-триггеры и идемпотентный create (INT-1) со связью на источник.
- **Форма.** Триггеры flows (`flows.mdc` § Триггеры), связь `sync_message` или файл письма.
- **Признак наличия.** Шаблон flow приёма, тест идемпотентности приёма.

### AI-5. Связи со всей платформой

- **Суть.** NetWorkle, документы, wiki, склад, календарь, сообщения Sync и сессии flow — с превью владельцев (INT-3).
- **Форма.** `WorkItemLinkKind` (`core/worktracker/models/types.py`); новый вид связи — `AskQuestion`.
- **Признак наличия.** Вид связи со страницей wiki в `WorkItemLinkKind`, превью каждого вида связи.

### AI-6. Присутствие на карточке

- **Суть.** Кто сейчас смотрит задачу, живые изменения без перезагрузки.
- **Форма.** `fetch_user_presence` (`core/realtime/presence.py`), Centrifugo.
- **Признак наличия.** Индикатор присутствия на карточке.

### AI-7. Сроки в календаре

- **Суть.** Срок задачи и дедлайн SLA — событие календаря исполнителя.
- **Форма.** Связь `calendar_event` (`mail.mdc` § Календарь).
- **Признак наличия.** Событие календаря по сроку задачи.

### AI-8. Стоимость работы агента по задаче

- **Суть.** Расход агента по сессии задачи на карточке.
- **Форма.** Billing spans и `UsageRecord` (`billing.mdc` § Канон); `решение продукта`.
- **Признак наличия.** Сумма расхода агента в карточке.

### AI-9. Похожие задачи и дубли

- **Суть.** Подсказка дублей при создании задачи.
- **Форма.** `решение продукта`: семантический индекс строится только по `file_id` (`rag.mdc` § Инварианты).
- **Признак наличия.** Подсказка дублей при создании.

## Не брать

- JSON-RPC реестр, диспетчер и OpenRPC (`$T/src/rpc/`) — команды `op_*` и REST-зеркало → `architecture.mdc` § Транспорт.
- Свой outbox, relay, шарды и лизы воркеров (`$T/src/tasks/relay.py`, `$T/src/tasks/leases.py`) — `platform:events` и `LaneCommit` → `events.mdc` § Канон.
- Kafka и Redis Streams за портом шины, CloudEvents (`$T/src/transports/`) — одна шина → `events.mdc` § Запреты.
- Двухуровневый кеш конфигурации (`$T/src/services/cache.py`) — Redis только с TTL → `database.mdc` § Redis.
- SSE-лента с poll по журналу (`$T/src/api/events_stream.py`) — Centrifugo → `architecture.mdc` § WS request-reply.
- Движок правил с действиями http_request, agent_call, notify, transition, create_task (`$T/src/services/rulesets.py`, `$T/src/services/trigger_exec.py`) — автоматизации во flows (AI-2) → `main.mdc` § Владельцы сущностей.
- Лента уведомлений в PG, шаблоны уведомлений, egress-подписки (`$T/src/services/notifications.py`, `$T/src/services/subscriptions.py`, `$T/src/tasks/egress.py`) — `notify_user` и webhook-tools flows → `events.mdc` § Уведомления.
- Матрица прав как чистая функция, политики ролей по ресурсам и статусам (`$T/src/domain/access.py`) — OpenFGA → `authorization.mdc` § Канон.
- Таблица таймеров с тиком (`$T/src/tasks/timers.py`) — scheduler → `taskiq.mdc` § Scheduler.
- Треды, реакции и шаблоны ответов комментариев (`$T/src/services/comments.py`) — Sync → `sync.mdc` § Инварианты.
- Вложения во внешнем S3-proxy и гранты хранилища (`$T/src/services/attachments.py`, `$T/src/services/storage_grants.py`) — Files → `files.mdc` § Инварианты.
- Секреты очереди в Vault — `apps/secrets` → `configuration.mdc` § Секреты и переменные.
- Репликация задач между инстансами (`$T/src/services/replication.py`, `$T/src/services/document.py`) — один инстанс Платформы с изоляцией `company_id`.
- IMAN, Symphony и сервисные учётки очереди (`$T/src/services/iman.py`, `$T/src/object_handlers/symphony.py`) — контур заказчика imanloc.
- EAV значений полей рядом с JSONB — только `attributes` (PRC-6).
- Reporting views в миграции домена — BI вне домена.
- Демо-данные и сид в `conf.json` — `conf.json` хранит только отличия → `configuration.mdc` § Канон.
- Один класс-сервис на все операции задачи (`$T/src/services/tasks.py`) — сервис на сценарий → `main.mdc` § Куда писать код.
- Монолитные страницы UI (карточка и настройки очереди на тысячи строк) — страница из компонентов kit и фабрик.
- Свой сервис темы, токены поверх платформенных, плагины сборки — `tokens.css` Платформы → `frontend.mdc` § Дизайн.
- Модульные кэши и ручной pub/sub во фронтенде — фабрики → `ui_factories.mdc` § Шесть фабрик.
- Embed-токены с `method_scope` и отдельный embed-бандл — задача в чужом SPA через core `platform-work-item-*` → `ui_components.mdc` § WorkItem в чужом UI.
- Сид с отпечатком конфигурации (`seed_state`) — дефолты очереди и доски создаёт сервис методом `ensure_*`.
