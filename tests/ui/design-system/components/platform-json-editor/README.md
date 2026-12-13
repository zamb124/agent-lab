# Json Editor

`platform-json-editor` импортируется из `@platform/lib/components/platform-json-editor.js`. Источник контракта: `core/frontend/static/lib/components/platform-json-editor.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для JSON редактора. Контрактный тест подтверждает: renders readonly value.

## Когда использовать

- Используйте `platform-json-editor` для JSON редактора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-json-editor.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-json-editor` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `readonly`, `showToolbar`, `fillParent`, `fullscreen`, `minHeight`, `validateJson`.
- Внутренние состояния рендера: `_invalid`, `_error`.
- DOM-события из реализации: `change`, `save`.
- Значимые элементы шаблона: `button`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- renders readonly value.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-label`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-json-editor');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-json-editor/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-json-editor/playwright.spec.py -v
```
