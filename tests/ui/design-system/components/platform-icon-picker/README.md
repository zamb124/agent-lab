# Icon Picker

`platform-icon-picker` импортируется из `@platform/lib/components/platform-icon-picker.js`. Источник контракта: `core/frontend/static/lib/components/platform-icon-picker.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-icon-picker.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для иконки выбора. Реализация строит интерфейс на `platform-icon` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-icon-picker` для иконки выбора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-icon-picker.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-icon-picker` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `icons`, `placeholder`, `disabled`.
- Внутренние состояния рендера: `_open`, `_anchor`.
- DOM-события из реализации: `change`.
- Значимые элементы шаблона: `platform-icon`, `button`, `platform-popover`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-icon-picker.spec.ts`](../../../../frontend_core/browser/components/platform-icon-picker.spec.ts).

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`, `Enter`, ` `; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-expanded`, `role`, role `listbox`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-icon-picker');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-icon-picker.spec.ts
uv run pytest tests/ui/design-system/components/platform-icon-picker/playwright.spec.py -v
```
