# Timezone Picker

`platform-timezone-picker` импортируется из `@platform/lib/components/platform-timezone-picker.js`. Источник контракта: `core/frontend/static/lib/components/platform-timezone-picker.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-timezone-picker.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для часового пояса выбора. Реализация строит интерфейс на `platform-field-shell` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-timezone-picker` для часового пояса выбора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-timezone-picker.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-timezone-picker` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `label`, `error`, `placeholder`, `disabled`, `name`.
- Внутренние состояния рендера: `_inputText`, `_listOpen`, `_anchor`.
- DOM-события из реализации: `input`, `change`.
- Значимые элементы шаблона: `platform-field-shell`, `input`, `platform-popover`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-timezone-picker.spec.ts`](../../../../frontend_core/browser/components/platform-timezone-picker.spec.ts).

## Клавиатура и доступность

Собственного обработчика клавиш нет; ввод и фокус опираются на нативный `<input>`. Дополнительные сочетания реализация не объявляет. Доступность в шаблоне закреплена через `role`, `aria-expanded`, `aria-autocomplete`, `aria-controls`, `aria-label`, role `combobox`, role `listbox`, role `option`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-timezone-picker');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-timezone-picker.spec.ts
uv run pytest tests/ui/design-system/components/platform-timezone-picker/playwright.spec.py -v
```
