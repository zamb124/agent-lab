# Цикл worktracker-evolution

Исполняемые шаги цикла из `../SKILL.md`, раздел «Цикл». Каталог возможностей — `capability-catalog.md`, перевод механизмов — `translation-map.md`.

## Preflight

```bash
git status --porcelain > /tmp/wt_evolution_preflight_status.txt
uv run python .cursor/skills/refactor-engineer/scripts/gates_report.py /tmp/wt_evolution_gates_before
uv run python -m scripts.gates.repo.rules_drift
```

- Файлы из `/tmp/wt_evolution_preflight_status.txt` — чужие правки: не трогаются, не откатываются, не форматируются, не коммитятся.
- `gates_report.py` — все шаги `make lint` без остановки на первом падении, один раз за запуск; красный шаг до среза — baseline, а не повод его скрыть.
- Прочитать целиком: `main.mdc`, `architecture.mdc`, `worktracker.mdc`, общую планку `.cursor/skills/frontend-engineer/references/ui-bar.md` с разбором честного состояния `.cursor/skills/frontend-engineer/references/immediate-intent.md` и дополнения `ui-bar.md`. По срезу — правила-владельцы: `database.mdc`, `events.mdc`, `authorization.mdc`, `taskiq.mdc`, `flows.mdc`, `flow_employee.mdc`, `networkle.mdc`, `sync.mdc`, `tools.mdc`, `testing.mdc`; срез с экраном — ещё `frontend.mdc`, `ui_factories.mdc`, `ui_components.mdc`, `ui_fields.mdc`.

## Статус

Повторяется на каждой итерации. Статус — факты кода сейчас.

### Инвентарь

```bash
rg -n "^class \w+\(.*PlatformModel" core/worktracker/models                     # таблицы
rg -n "^    \w+: " core/worktracker/models/work_item.py                          # поля WorkItem
rg -n '"worktracker/[a-z_]+/[a-z_]+_requested"' apps/worktracker/realtime/command_router.py   # команды
rg -n "register_platform_event\(" -A 2 core/worktracker/events.py               # push
rg -n "key: '" apps/worktracker/ui/app/worktracker-app.ts                       # маршруты и навигация
rg -n "name: 'worktracker/" core/frontend/static/lib/events/resources apps/worktracker/ui/events/resources   # фабрики
rg -n "publish\(" apps/worktracker/realtime/command_router.py
rg -n "sandbox_tool" -A 2 apps/flows/tools/worktracker                               # builtin tools
ls migrations/worktracker tests/worktracker/unit tests/worktracker/integration tests/worktracker/api
```

- Вызывающие и потребители — граф `codebase-memory-mcp` (проект `Users-viktor-shved-PycharmProjects-agent-lab`): `search_graph` по `WorkItemService`, `WorkItem`, `WorkQueue`, `Board`, затем `trace_path` к вызывающим. Без MCP — `rg -n "WorkItemService|work_item_service|WorkItem\b" apps core --type py`.
- UI-находки границы — `uv run python -m scripts.tools.ui_audit --json /tmp/wt_evolution_ui_audit.json`, строки с `apps/worktracker/ui` и `platform-work-item`.
- Тесты домена — `make test-up` один раз за запуск, затем `uv run pytest tests/worktracker/ -q`.

### Отклонения от канона

Граница — `core/worktracker` и `apps/worktracker`. Совпадение — кандидат: открыть код, вызывающих и норму-владельца.

```bash
rg -n "raise (ValueError|PermissionError|KeyError|RuntimeError)\(" core/worktracker apps/worktracker   # → Platform*Error
rg -n "\b(WorkItem|WorkQueue|Board|WorkItemComment)\.[a-z_]+\(" apps/worktracker/realtime apps/worktracker/api   # op_* и REST в обход сервиса
rg -n "le=1000|count_for_filters|OffsetPage\[" core/worktracker apps/worktracker   # лимит больше 200, COUNT(*), ленты без CursorPage
rg -n ' or (\[\]|\{\}|""|0)(\)|,|$| )' core/worktracker apps/worktracker -g '*.py'   # or-фолбек
rg -n "except Exception|except:\s*$" core/worktracker apps/worktracker          # широкий except
rg -n "class \w+List\(" core/worktracker apps/worktracker                       # свой список вместо ListResponse
uv run basedpyright --level warning --warnings core/worktracker apps/worktracker
```

| Находка | Норма | Приоритет |
|---|---|---|
| встроенное исключение как исход границы | `architecture.mdc` § Ошибки границы | P1 |
| `op_*` читает модель или содержит ветки сценария | `main.mdc` § Куда писать код | P1 |
| лента offset с `COUNT(*)`, `limit` больше 200, срез списка в памяти | `architecture.mdc` § Пагинация | P1 |
| `or`-фолбек, широкий `except` | `main.mdc` § Запреты | P1 |
| свой `*List` вместо `ListResponse` | `architecture.mdc` § Пагинация | P1 |
| ошибка basedpyright, красный гейт или тест в границе | `main.mdc` § Lint gate | P0 |

Срезы P1 ведутся процедурой `refactor-engineer` (backend) или режимом `audit` скила `frontend-engineer` (UI): контракт среза, детектор, сквозная правка всех вызывающих, проверка.

### Планка UI

Граница — экраны `apps/worktracker/ui` и `platform-work-item-*` в core. Пути передаются явными аргументами: в zsh переменная со списком путей не разбивается на слова.

```bash
rg -n "var\(--motion-duration-[a-z]+\) (ease|linear|ease-in|ease-out|ease-in-out)\b|\b[0-9]+(\.[0-9]+)?m?s (ease|linear)|cubic-bezier\(" apps/worktracker/ui core/frontend/static/lib/components/platform-work-item-*.ts -g '*.ts'   # кривая или длительность не токеном
rg -n "transition:[^;]*\b(width|height|top|left|max-height|padding|margin)\b" apps/worktracker/ui core/frontend/static/lib/components/platform-work-item-*.ts -g '*.ts'   # layout-анимация
rg -n "#[0-9a-fA-F]{3,8}\b|rgba?\(" apps/worktracker/ui core/frontend/static/lib/components/platform-work-item-*.ts -g '*.ts'   # цвет не токеном
rg -n "platform-spinner" apps/worktracker/ui core/frontend/static/lib/components/platform-work-item-*.ts -g '*.ts'   # спиннер вместо skeleton
rg -n "motion-skeleton" apps/worktracker/ui core/frontend/static/lib/components/platform-work-item-*.ts -g '*.ts'   # skeleton есть
rg -n "platformConfirm" apps/worktracker/ui core/frontend/static/lib/components/platform-work-item-*.ts -g '*.ts'   # confirm на обратимом действии
rg -n "@keydown|'keydown'" apps/worktracker/ui core/frontend/static/lib/components/platform-work-item-*.ts -g '*.ts'   # локальный хоткей вместо реестра
```

- Честность состояния — секция «Намерение» `scripts/tools/ui_audit.py`; находки в `apps/worktracker/ui`, `core/frontend/static/lib/components/platform-work-item-*.ts` и `core/frontend/static/lib/events/resources/work-items.resource.ts` — граница worktracker.
- Замер каждого экрана — раздел «Замер» общей планки, сценарии — `ui-bar.md`, раздел «Сценарии замера»: один раз за запуск и после каждого среза с экраном.
- Находка ниже планки — P2, регрессия планки относительно прошлого замера — P0.

| Находка | Закон общей планки | Приоритет |
|---|---|---|
| результат мутации до исхода, тихий откат, намерение в полях компонента, `silent: true` у мутации без показа `op.error` | 1 | P1 |
| элемент мутации без маркера намерения, нет четырёх исходов в сценарии | 1 | P2 |
| кривая, длительность или цвет не токеном, layout-анимация | 4, 10 | P2 |
| спиннер на загрузке экрана или блока, нет skeleton | 2, 3 | P2 |
| confirm на обратимом действии, «Сохранить» для одного поля | 7 | P2 |
| локальный хоткей, сценарий не проходится без мыши | 6 | P2 |
| бюджет нарушен в сценарии | раздел «Бюджеты» | P2 |
| планка экрана упала после среза | раздел «Приёмка экрана» | P0 |

### Шаблон статуса

```text
## Статус worktracker
Модель: <N> таблиц — <классы>; поля WorkItem: <N>.
Контракт: команд <N>, push <N>, маршрутов UI <N>, фабрик <N>, builtin tools <N>, агентских скилов <N>.
Тесты: <файлы>; прогон <зелёный | красные: список>.
Отклонения от канона: <файл:строка → норма> | нет.
Планка UI: <экран → нарушенные законы и бюджеты> | все экраны на планке.
Baseline: make lint <зелёный | красные шаги>; rules_drift <0 | N>.
```

## Дельта источника

Коммит сверки записан в шапке `capability-catalog.md`.

```bash
IMANLOC=/Users/viktor-shved/PycharmProjects/imanloc
SYNCED=$(rg -o "Коммит сверки: \`([0-9a-f]+)\`" -r '$1' .cursor/skills/worktracker-evolution/references/capability-catalog.md)
git -C "$IMANLOC" log --oneline "$SYNCED"..HEAD -- ./apps/tracker ./.cursor/rules/tracker
git -C "$IMANLOC" diff --stat "$SYNCED"..HEAD -- ./apps/tracker ./.cursor/rules/tracker
git -C "$IMANLOC" status --porcelain -- ./apps/tracker ./.cursor/rules/tracker
git -C "$IMANLOC" log -1 --format=%h -- ./apps/tracker ./.cursor/rules/tracker
```

- Каждый новый коммит и незакоммиченный файл читается по диффу: новая механика → новая запись каталога с вердиктом, нашей формой и признаком наличия; изменение известной механики → правка записи; рефакторинг без новой механики → ничего.
- Смысл источника, кроме кода: канон `$IMANLOC/.cursor/rules/tracker/tracker.mdc` (разделы 4 — один механизм правил, 6 — идемпотентность, 9 — два уровня прав, 14.6 — UX-канон, 17 — границы сущностей, 18 — журнал), требования `$IMANLOC/apps/tracker/req-309-coverage.md` (заголовки `## NN.`), backend `$IMANLOC/apps/tracker/src/`, UI `$IMANLOC/apps/tracker/ui/src/features/` и `$IMANLOC/apps/tracker/ui/src/ui/tracker/`.
- После сверки коммит в шапке каталога равен выводу последней команды блока.
- Каталог `$IMANLOC` недоступен — блокер `source_unavailable`: матрица строится по каталогу возможностей, дельта помечается непроверенной.

## Матрица

Каждая запись каталога проверяется по её признаку наличия в коде.

```text
| Возможность | Группа | Вердикт | Наша форма | Статус | Доказательство |
|---|---|---|---|---|---|
| <запись каталога> | <группа> | <вердикт> | <модель · op_* · экран · tool> | <статус> | <файл:символ | команда> |
```

| Статус | Когда |
|---|---|
| `есть` | признак найден, тест инварианта есть, агентский путь есть, экран проходит приёмку `ui-bar.md` |
| `частично` | признак найден, но нет экрана, экран ниже планки UI, нет агентского пути или теста инварианта |
| `нет` | признака в коде нет |
| `не берём` | вердикт `не брать` или отказ пользователя |

Статус не хранится в каталоге: он вычисляется заново на каждой итерации.

## План

```text
## План улучшений
1. [P<n>] <возможность | отклонение> — ценность: <человеку> / <агенту>; корни: <нет | список>; развилка: <нет | вопрос>; размер: <S | M | L>.
2. ...
```

- Порядок — `../SKILL.md`, раздел «Приоритет срезов».
- Строка плана ссылается на запись каталога, отклонение от канона или корень.
- В `loop` строки плана — пункты `TodoWrite`: текущий срез `in_progress`, закрытый — `completed`, отложенный блокером — `cancelled` с причиной в отчёте.
- В `plan` и в режиме планирования Cursor запуск заканчивается этим шагом.

## Проверка

```bash
make test-up
uv run pytest tests/worktracker/ -q
uv run pytest tests/realtime/test_worktracker_commands.py -q
uv run pytest tests/networkle/test_networkle_work_item_pairing.py -q                       # затронут контракт WorkItem
uv run pytest tests/ui/e2e/test_worktracker_operators.py tests/ui/e2e/test_worktracker_hitl_chat.py -q   # затронут экран
make lint <path>
make ui
make check-events-canon
uv run python -m scripts.gates.authz.canon
uv run python -m scripts.gates.authz.dual_write
uv run python -m scripts.gates.repo.rules_drift
uv run python .cursor/skills/refactor-engineer/scripts/gates_report.py /tmp/wt_evolution_gates_after
```

- Затронуты HITL или flow-сотрудник — тесты из `worktracker.mdc` § Гейты.
- Экран среза — приёмка общей планки и дополнений `ui-bar.md`: `make app` (занятые порты — `make app APP_KILL=1`), `http://localhost:8021/worktracker`, замер по разделу «Замер» общей планки в каждом сценарии экрана; каждый закон «да» с доказательством, каждый бюджет выполнен; каждая мутация — в четырёх исходах; скриншоты desktop `1440x1024` и mobile `390x844` в light и dark до и после, кадры маркера намерения и отказа — в отчёт; перф-отчёт e2e — `artifacts/ui-perf/SUMMARY.md`.
- Детекторы раздела «Планка UI» в границе среза — 0 находок.
- Новых падений относительно `/tmp/wt_evolution_gates_before` нет; красное из-за среза чинится до зелёного.

## Отчёт итерации

По-русски, кратко, результат до процесса:

- срез, инвариант, норма-владелец; стек рекурсии, если был;
- что появилось и что убрано: модели, команды, push, builtin tools, фабрики, экраны, тесты — поимённо;
- матрица до → после по затронутым записям;
- планка UI: по каждому экрану среза — законы и бюджеты до → после, скриншоты desktop и mobile, light и dark;
- проверки: гейты до и после, тесты;
- **Найдено и не исправлено** — каждая находка с приоритетом и предлагаемым срезом; пусто — «нет»;
- следующий срез из свежего статуса.

## Обновление скила

- Каталог: новые записи из дельты источника, вердикт по решению пользователя, коммит сверки. Статус записей в каталог не пишется.
- Карта перевода: появился механизм Платформы, который закрывает механизм источника, — новая строка `translation-map.md`.
- Путь, символ или команда скила разошлись с кодом — правка в той же итерации; проверка — `uv run python -m scripts.gates.repo.rules_drift`.
