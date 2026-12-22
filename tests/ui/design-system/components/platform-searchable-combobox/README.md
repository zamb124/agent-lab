# Searchable Combobox

`platform-searchable-combobox` импортируется из `@platform/lib/components/platform-searchable-combobox.js`. Источник контракта: `core/frontend/static/lib/components/platform-searchable-combobox.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-searchable-combobox.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для поискового списка. Реализация строит интерфейс на `input` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-searchable-combobox` для поискового списка; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-searchable-combobox.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-searchable-combobox` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `options`, `label`, `placeholder`, `emptyLabel`, `createLabel`, `createQueryLabel`, `ariaLabel`, `density`.
- Внутренние состояния рендера: `_open`, `_input`, `_editing`, `_anchor`.
- DOM-события из реализации: `change`, `create`.
- Значимые элементы шаблона: `input`, `platform-field-shell`, `platform-popover`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-searchable-combobox.spec.ts`](../../../../frontend_core/browser/components/platform-searchable-combobox.spec.ts).

## Клавиатура и доступность

Собственного обработчика клавиш нет; ввод и фокус опираются на нативный `<input>`. Дополнительные сочетания реализация не объявляет. Доступность в шаблоне закреплена через `aria-selected`, `role`, `aria-label`, role `listbox`, role `option`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-searchable-combobox');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-searchable-combobox.spec.ts
uv run pytest tests/ui/design-system/components/platform-searchable-combobox/playwright.spec.py -v
```
