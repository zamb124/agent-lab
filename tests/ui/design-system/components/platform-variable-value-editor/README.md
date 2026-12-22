# Variable Value Editor

`platform-variable-value-editor` импортируется из `@platform/lib/components/variables/platform-variable-value-editor.js`. Источник контракта: `core/frontend/static/lib/components/variables/platform-variable-value-editor.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-variable-editing.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для переменной значения редактора. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-variable-value-editor` для переменной значения редактора; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/variables/platform-variable-value-editor.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-variable-value-editor` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `valueKind`, `value`, `expression`, `readonly`.
- DOM-события из реализации: `change`.
- Значимые элементы шаблона: `button`, `platform-field`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Переключение между значением и выражением сохраняет оба черновика. Одно изменение поля даёт одно событие.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-variable-value-editor');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-variable-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-variable-value-editor/playwright.spec.py -v
```
