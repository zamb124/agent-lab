# Code Editor

`platform-code-editor` импортируется из `@platform/lib/components/platform-code-editor.js`. Источник контракта: `core/frontend/static/lib/components/platform-code-editor.ts`, `manifest.yaml` и `tests/frontend_core/browser/flows/code-editor-scroll.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для кода редактора.

## Когда использовать

- Используйте `platform-code-editor` для кода редактора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-code-editor.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-code-editor` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `language`, `readonly`, `showToolbar`, `fillParent`, `lineWrapping`, `minHeight`, `extensionsFactory`.
- Публичные методы: `insertAtCursor`.
- DOM-события из реализации: `save`, `change`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Вместе с другими редакторами проверяются фон и нумерация строк CodeMirror при смене темы.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-code-editor');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/flows/code-editor-scroll.spec.ts
uv run pytest tests/ui/design-system/components/platform-code-editor/playwright.spec.py -v
```
