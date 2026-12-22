# Work Item Board

`platform-work-item-board` импортируется из `@platform/lib/components/platform-work-item-board.js`. Источник контракта: `core/frontend/static/lib/components/platform-work-item-board.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-task-surfaces.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для рабочей задачи доски. Реализация строит интерфейс на `platform-work-item-row` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-work-item-board` для рабочей задачи доски; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-work-item-board.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-work-item-board` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `items`, `selectedWorkItemId`.
- Внутренние состояния рендера: `_dragOverState`.
- DOM-события из реализации: `work-item-changed`, `work-item-open`.
- Значимые элементы шаблона: `platform-work-item-row`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Пробел открывает задачу один раз. Ошибка и ожидание отображаются у своих карточек.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `aria-busy`, `role`, role `status`, role `alert`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-work-item-board');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-task-surfaces.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-board/playwright.spec.py -v
```
