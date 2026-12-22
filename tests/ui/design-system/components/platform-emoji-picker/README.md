# Emoji Picker

`platform-emoji-picker` импортируется из `@platform/lib/components/platform-emoji-picker.js`. Источник контракта: `core/frontend/static/lib/components/platform-emoji-picker.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-emoji-picker.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для эмодзи выбора. Реализация строит интерфейс на `platform-emoji-picker` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-emoji-picker` для эмодзи выбора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-emoji-picker.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-emoji-picker` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`.
- Внутренние состояния рендера: `_query`.
- DOM-события из реализации: `emoji-select`, `emoji-clear`.
- Значимые элементы шаблона: `platform-emoji-picker`, `platform-icon`, `input`, `button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-emoji-picker.spec.ts`](../../../../frontend_core/browser/components/platform-emoji-picker.spec.ts).

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-label`, `role`, `aria-selected`, role `listbox`, role `option`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-emoji-picker');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-emoji-picker.spec.ts
uv run pytest tests/ui/design-system/components/platform-emoji-picker/playwright.spec.py -v
```
