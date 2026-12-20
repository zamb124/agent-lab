# Field Date

`platform-field-date` импортируется из `@platform/lib/components/fields/platform-field-date.js`. Источник контракта: `core/frontend/static/lib/components/fields/platform-field-date.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для поля даты. Поле использует `platform-date-picker`.

## Когда использовать

- Используйте `platform-field-date` для поля даты; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/fields/platform-field-date.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-field-date` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `mode`, `disabled`, `datetime`, `placeholder`, `fieldFeedback`.
- DOM-события из реализации: `change`.
- Значимые элементы шаблона: `input`, `platform-date-picker`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Проверка проходит через `platform-field` до `platform-date-picker`. При исправлении ошибки фокус сохраняется. Отключение блокирует ввод.

## Клавиатура и доступность

В режиме редактирования `fieldFeedback` передаёт ошибку и подсказку до элемента с фокусом через вложенные Shadow DOM. Ошибка имеет приоритет и устанавливает `aria-invalid`. После исправления `aria-description` снова содержит подсказку, если она задана.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-field-date');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-field-date/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-field-date/playwright.spec.py -v
```
