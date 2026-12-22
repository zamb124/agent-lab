# Resizable Split

`platform-resizable-split` импортируется из `@platform/lib/components/platform-resizable-split.js`. Источник контракта: `core/frontend/static/lib/components/platform-resizable-split.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-resizable-split.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для изменяемого разделителя. Реализация строит интерфейс на `platform-resizable-split` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-resizable-split` для изменяемого разделителя; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-resizable-split.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-resizable-split` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `size`, `minSize`, `maxSize`, `side`, `storageKey`, `storageScope`, `disabled`, `collapsed`, `collapsedSize`.
- DOM-события из реализации: `split-resize`. При перетаскивании разделитель применяет последнее движение указателя за кадр. При отпускании применяет оставшееся движение и сохраняет ширину. Escape, отмена жеста и потеря фокуса окна возвращают исходную ширину.
- Значимые элементы шаблона: `platform-resizable-split`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-resizable-split.spec.ts`](../../../../frontend_core/browser/components/platform-resizable-split.spec.ts).

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `role`, `tabindex`, `aria-orientation`, `aria-valuenow`, `aria-valuemin`, `aria-valuemax`, `aria-label`, role `separator`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-resizable-split');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-resizable-split.spec.ts
uv run pytest tests/ui/design-system/components/platform-resizable-split/playwright.spec.py -v
```
