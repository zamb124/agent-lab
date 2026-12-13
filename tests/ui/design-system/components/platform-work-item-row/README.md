# Work Item Row

`platform-work-item-row` импортируется из `@platform/lib/components/platform-work-item-row.js`. Источник контракта: `core/frontend/static/lib/components/platform-work-item-row.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для рабочей задачи строки. Реализация строит интерфейс на `platform-user-chip` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-work-item-row` для рабочей задачи строки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-work-item-row.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-work-item-row` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `item`, `workItemId`, `selected`, `showPreview`.
- Внутренние состояния рендера: `_loadedItem`.
- DOM-события из реализации: `work-item-open`.
- Значимые элементы шаблона: `platform-user-chip`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Enter`, ` `; это её клавиатурный контракт. Доступность в шаблоне закреплена через `role`, `tabindex`, role `button`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-work-item-row');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-work-item-row/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-work-item-row/playwright.spec.py -v
```
