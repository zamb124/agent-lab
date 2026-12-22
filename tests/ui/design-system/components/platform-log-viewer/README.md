# Log Viewer

`platform-log-viewer` импортируется из `@platform/lib/components/platform-log-viewer.js`. Источник контракта: `core/frontend/static/lib/components/platform-log-viewer.ts`, `manifest.yaml` и `tests/frontend_core/browser/flows/observability-modals-polling.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для логов просмотра. Реализация строит интерфейс на `platform-spinner` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-log-viewer` для логов просмотра; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-log-viewer.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-log-viewer` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `entries`, `loading`, `emptyLabel`.
- Внутренние состояния рендера: `_expandedKey`.
- DOM-события из реализации: `copy-request`.
- Значимые элементы шаблона: `platform-spinner`, `platform-icon`, `button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- После повторного запроса в просмотрщике появляется полученная строка журнала.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `role`, `aria-hidden`, `aria-label`, role `list`, role `listitem`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-log-viewer');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/flows/observability-modals-polling.spec.ts
uv run pytest tests/ui/design-system/components/platform-log-viewer/playwright.spec.py -v
```
