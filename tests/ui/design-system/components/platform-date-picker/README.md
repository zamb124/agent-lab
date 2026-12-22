# Date Picker

`platform-date-picker` импортируется из `@platform/lib/components/platform-date-picker.js`. Источник контракта: `core/frontend/static/lib/components/platform-date-picker.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/date-picker-dialog.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для даты выбора. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-date-picker` для даты выбора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-date-picker.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-date-picker` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `mode`, `selection`, `valueFormat`, `value`, `min`, `max`, `step`, `locale`, `disabled`, `readonly`, `required`, `placeholder`, `label`, `leadingIcon`, `embedded`, `hideTriggerIcon`, `compact`, `open`.
- Внутренние состояния рендера: `_viewYear`, `_viewMonth`, `_focusedDateIso`, `_activeTimeTarget`, `_singleDate`, `_rangeStart`, `_rangeEnd`, `_singleTime`, `_rangeStartTime`, `_rangeEndTime`.
- Публичные методы: `requestOpen`, `willUpdateOpenState`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `button`, `platform-icon`, `input`, `platform-popover`, `platform-field-shell`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Проверяются положение календаря на коротком экране, перевод дней недели и подписи времени.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`, `Enter`, `ArrowDown`, `ArrowUp`, `ArrowLeft`, `ArrowRight`, `Home`, `End`, `PageUp`, `PageDown`, ` `; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-expanded`, `role`, `aria-modal`, `aria-label`, `aria-live`, `tabindex`, `aria-selected`, role `dialog`, role `grid`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-date-picker');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/date-picker-dialog.spec.ts
uv run pytest tests/ui/design-system/components/platform-date-picker/playwright.spec.py -v
```
