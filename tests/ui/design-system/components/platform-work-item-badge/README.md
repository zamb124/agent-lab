# Work Item Badge

`platform-work-item-badge` импортируется из `@platform/lib/components/platform-work-item-badge.js`. Источник контракта: `core/frontend/static/lib/components/platform-work-item-badge.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для рабочей задачи бейджа. Реализация строит интерфейс на `platform-work-item-preview` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-work-item-badge` для рабочей задачи бейджа; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-work-item-badge.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-work-item-badge` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `workItemId`, `item`, `size`, `variant`, `interactive`, `showPreview`, `embedded`.
- Внутренние состояния рендера: `_previewOpen`, `_previewAnchorRect`, `_previewPinned`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-work-item-preview`, `platform-user-chip`, `button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-work-item-badge.spec.ts`](../../../../frontend_core/browser/components/platform-work-item-badge.spec.ts).

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-work-item-badge');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-work-item-badge/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-badge/playwright.spec.py -v
```
