# Field Enum

`platform-field-enum` импортируется из `@platform/lib/components/fields/platform-field-enum.js`. Источник контракта: `core/frontend/static/lib/components/fields/platform-field-enum.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для поля варианта. Поле использует `input[role=combobox]`.

## Когда использовать

- Используйте `platform-field-enum` для поля варианта; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/fields/platform-field-enum.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-field-enum` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `mode`, `disabled`, `config`, `placeholder`, `fieldFeedback`.
- По умолчанию список добавляет пункт сброса. Задайте `config.allowBlank: false`, если выбор обязателен или каталог уже содержит вариант для сброса.
- При `config.remote: true` поле отправляет `enum-search` с `detail.query` при открытии и вводе. Передайте найденные варианты в `config.values` вместе с текущим выбором. `config.loading` и `config.failed` показывают состояние поиска, `config.valueLabel` подписывает ID под названием. Только выбор из списка меняет значение. Escape и потеря фокуса сохраняют прежний выбор.
- Внутренние состояния рендера: `_filterQuery`, `_listOpen`.
- DOM-события из реализации: `change`.
- Значимые элементы шаблона: `select`, `platform-icon`, `input`, `button`, `platform-popover`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Проверка проходит через `platform-field` до `input[role=combobox]`. При исправлении ошибки фокус сохраняется. Отключение блокирует ввод.

## Клавиатура и доступность

В режиме редактирования `fieldFeedback` передаёт ошибку и подсказку до элемента с фокусом через вложенные Shadow DOM. Ошибка имеет приоритет и устанавливает `aria-invalid`. После исправления `aria-description` снова содержит подсказку, если она задана.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-field-enum');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/ui/design-system/components/platform-field-enum/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-enum/playwright.spec.py -v
```
