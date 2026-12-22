# Variable Input

`platform-variable-input` импортируется из `@platform/lib/components/platform-variable-input.js`. Источник контракта: `core/frontend/static/lib/components/platform-variable-input.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-variable-input.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для переменной ввода. Реализация строит интерфейс на `platform-field-shell` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-variable-input` для переменной ввода; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-variable-input.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-variable-input` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `label`, `placeholder`, `previewValues`, `statePreview`, `variableCatalog`, `statePaths`, `syntax`.
- DOM-события из реализации: `change`.
- Значимые элементы шаблона: `platform-field-shell`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- [Подсветка переменных и событие при изменении текста](../../../../frontend_core/browser/components/platform-variable-input.spec.ts).

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-variable-input');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-variable-input.spec.ts
uv run pytest tests/ui/design-system/components/platform-variable-input/playwright.spec.py -v
```
