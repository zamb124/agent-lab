# Command Palette

`platform-command-palette` импортируется из `@platform/lib/components/platform-command-palette.js`. Источник контракта: `core/frontend/static/lib/components/platform-command-palette.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-command-palette.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для команд палитры. Реализация строит интерфейс на `platform-command-palette` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-command-palette` для команд палитры; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-command-palette.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-command-palette` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `open`, `placeholder`, `provider`.
- Внутренние состояния рендера: `_query`, `_items`, `_activeIndex`, `_loading`.
- DOM-события из реализации: `palette-close`, `palette-select`.
- Значимые элементы шаблона: `platform-command-palette`, `platform-icon`, `input`, `button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-command-palette.spec.ts`](../../../../frontend_core/browser/components/platform-command-palette.spec.ts).

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`, `Enter`, `ArrowDown`, `ArrowUp`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `role`, `aria-modal`, `aria-expanded`, `aria-controls`, `aria-selected`, role `dialog`, role `combobox`, role `listbox`, role `option`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-command-palette');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-command-palette.spec.ts
uv run pytest tests/ui/design-system/components/platform-command-palette/playwright.spec.py -v
```
