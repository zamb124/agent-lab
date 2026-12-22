# Trace Viewer

`platform-trace-viewer` импортируется из `@platform/lib/components/platform-trace-viewer.js`. Источник контракта: `core/frontend/static/lib/components/platform-trace-viewer.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-trace-viewer.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для трейса просмотра. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-trace-viewer` для трейса просмотра; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-trace-viewer.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-trace-viewer` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `roots`, `displayMode`.
- Внутренние состояния рендера: `_search`.
- DOM-события из реализации: `trace-span-select`.
- Значимые элементы шаблона: `button`, `platform-field`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-trace-viewer.spec.ts`](../../../../frontend_core/browser/components/platform-trace-viewer.spec.ts).

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `role`, `aria-label`, `aria-pressed`, role `group`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-trace-viewer');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-trace-viewer.spec.ts
uv run pytest tests/ui/design-system/components/platform-trace-viewer/playwright.spec.py -v
```
