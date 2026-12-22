# Schema Editor

`platform-schema-editor` импортируется из `@platform/lib/components/schema/platform-schema-editor.js`. Источник контракта: `core/frontend/static/lib/components/schema/platform-schema-editor.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-schema-editor.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для схемы редактора. Реализация строит интерфейс на `platform-icon` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-schema-editor` для схемы редактора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/schema/platform-schema-editor.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-schema-editor` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `mode`, `defaultMode`, `readonly`, `fillParent`, `showPreview`, `minHeight`, `display`, `gap`, `flex`, `height`, `padding`, `border`, `background`, `color`, `overflow`, `type`, `properties`, `required`, `uiType`.
- Внутренние состояния рендера: `_internalMode`, `_rows`, `_rest`, `_advanced`, `_advancedReasons`, `_jsonText`, `_jsonInvalid`, `_jsonError`, `_formError`, `_syncToken`.
- DOM-события из реализации: `mode-change`, `schema-change`.
- Значимые элементы шаблона: `platform-icon`, `platform-button`, `platform-schema-parameter-card`, `platform-json-editor`, `platform-segmented-control`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- [Добавление параметра и переключение на JSON для сложной схемы](../../../../frontend_core/browser/components/platform-schema-editor.spec.ts).

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `aria-label`, `role`, role `status`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-schema-editor');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-schema-editor.spec.ts
uv run pytest tests/ui/design-system/components/platform-schema-editor/playwright.spec.py -v
```
