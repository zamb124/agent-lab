# Field

`platform-field` импортируется из `@platform/lib/components/fields/platform-field.js`. Источник контракта: `core/frontend/static/lib/components/fields/platform-field.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для поля. Реализация строит интерфейс на `platform-field-shell` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-field` для поля; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/fields/platform-field.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-field` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `type`, `value`, `mode`, `label`, `disabled`, `config`, `placeholder`, `inputType`, `suggestions`, `hint`, `hintSummary`, `hintDetails`, `hintDocHref`, `hintDocLabel`, `pillDensity`, `pillEmbed`, `error`.
- Внутренние состояния рендера: `_focused`.
- DOM-события из реализации: `change`.
- Значимые элементы шаблона: `platform-field-shell`, `platform-field-string`, `platform-field-text`, `platform-field-number`, `platform-field-boolean`, `platform-field-date`, `platform-field-enum`, `platform-field-array`, `platform-field-object`, `platform-field-external-refs`, `platform-help-hint`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `role`, role `alert`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-field');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-kit -- tests/ui/design-system/components/platform-field/contract.spec.js
uv run pytest tests/ui/design-system/components/platform-field/playwright.spec.py -v
```
