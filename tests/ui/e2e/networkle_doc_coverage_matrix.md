# NetWorkle — матрица покрытия документационными инструкциями

Статусы: ✅ опубликовано · 🚧 в работе · 📝 запланировано · ⛔ не документируем.

`networkle-app`, `/networkle/` на `system.<subdomain>:9003`, fixture `networkle_ui`
(зависит от `networkle_service` + `rag_service`).

## UI-поверхности (16 страниц)

| Страница | Что видит пользователь |
|---|---|
| `namespaces-page`, `networkle-namespace-page`, `namespace-detail-page` | Пространства — контейнеры сущностей |
| `entities-page`, `entity-create-page`, `entity-detail-page` | Записи NetWorkle и их карточки |
| `graph-page` | Граф связей сущностей |
| `daily-notes-page`, `note-page` | Ежедневные заметки |
| `tasks-page`, `namespace-tasks-page` | Задачи |
| `suggests-page` | Быстрые предложения/разбор |
| `templates-page` | Шаблоны пространств |
| `relationship-types-page` | Типы связей |
| `access-requests-page` | Заявки на доступ |
| `namespace-integrations-page` | Интеграции пространства |
| `settings-hub-page` | Хаб настроек |

## Блоки и инструкции

### general — Общее

| Уровень | doc_slug | Инструкция | Тест | Статус |
|---|---|---|---|---|
| 1 | `networkle-shell` | Оболочка сервиса | готовый | ✅ |
| 1 | `networkle-settings-hub` | Хаб настроек | готовый | ✅ |
| 1 | `networkle-first-entity` | Пространство → тип → первая запись (featured) | `test_networkle_doc_getting_started.py` | ✅ |
| 1 | `networkle-namespaces-tour` | Пространства и что в них живёт | `test_networkle_doc_getting_started.py` | ✅ |

### entities (новый тег)

| Уровень | doc_slug | Инструкция | Тест | Статус |
|---|---|---|---|---|
| 2 | `entity-detail-and-links` | Карточка записи и связи | `test_networkle_doc_entities.py` | ✅ |
| 2 | `graph-explore` | Граф связей: навигация и фильтры | `test_networkle_graph_workspace.py` | ✅ |
| 3 | `relationship-types` | Свои типы связей | `test_networkle_doc_entities.py` | ✅ |

### notes (новый тег)

| Уровень | doc_slug | Инструкция | Тест | Статус |
|---|---|---|---|---|
| 2 | `daily-notes` | Ежедневные заметки и привязка к записям | `test_networkle_doc_notes.py` | ✅ |
| 2 | `suggests-quick-add` | Быстрый разбор предложений | `test_networkle_doc_notes.py` | ✅ |
| 3 | `ai-note-analysis` | AI-анализ заметки | `test_networkle_doc_notes.py` | ✅ |

### tasks — Задачи

| Уровень | doc_slug | Инструкция | Тест | Статус |
|---|---|---|---|---|
| 2 | `hitl-open-from-networkle` | Открыть задачу из NetWorkle | `test_hitl_operator_matrix.py` | ✅ |
| 2 | `tasks-in-networkle` | Задачи пространства | `test_networkle_tasks_workspace.py` | ✅ |

### setup (новый тег)

| Уровень | doc_slug | Инструкция | Тест | Статус |
|---|---|---|---|---|
| 3 | `templates-library` | Пространство из шаблона | `test_networkle_doc_spaces.py` | ✅ |
| 3 | `access-requests` | Заявки и гранты доступа | `test_networkle_doc_spaces.py` | ✅ |
| 3 | `namespace-integrations` | Подключения пространства | `test_networkle_doc_spaces.py` | ✅ |

## Долг и заметки

- Существующие e2e: `test_networkle_graph_workspace.py`, `test_networkle_tasks_workspace.py` — часть маршрутов уже прогнана, добавить маркеры.
- featured_slug: `networkle-first-entity` (после создания; до него — `networkle-shell`).
- Теги `entities`/`notes`/`setup` добавить в taxonomy по мере появления первых сценариев (иначе warning unused-tag).
