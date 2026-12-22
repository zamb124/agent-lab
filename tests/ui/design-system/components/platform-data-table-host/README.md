# Data Table Host

`platform-data-table-host` импортируется из `@platform/lib/components/platform-data-table-host.js`. Источник контракта: `core/frontend/static/lib/components/platform-data-table-host.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-table-editing.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для данных таблицы хоста. Реализация строит интерфейс на `platform-button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-data-table-host` для данных таблицы хоста; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-data-table-host.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-data-table-host` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `openConfig`, `fileId`, `tableName`, `viewMode`, `pageSize`, `interaction`, `chrome`, `suspended`.
- Внутренние состояния рендера: `_schema`, `_rows`, `_nextCursor`, `_hasMore`, `_loading`, `_error`, `_columnFilters`, `_draftColumnName`, `_draftColumnType`, `_draftTableName`, `_showAddColumn`, `_showAddTable`, `_editing`, `_formError`, `_deletingRowId`, `_exporting`.
- Публичные методы: `showAddColumn`, `showAddTable`.
- DOM-события из реализации: `data-table-schema`, `editor-error`, `document-state`.
- Значимые элементы шаблона: `platform-button`, `platform-icon`, `platform-field`, `input`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Перестановка строк сохраняет черновик и выделение. Escape возвращает фокус в ячейку. Старый ответ не подменяет свежие строки.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`, `Enter`, `Tab`, `F2`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-label`, `aria-pressed`, `aria-hidden`, `tabindex`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-data-table-host');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-table-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-data-table-host/playwright.spec.py -v
```
