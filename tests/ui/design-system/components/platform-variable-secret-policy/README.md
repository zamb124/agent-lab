# Variable Secret Policy

`platform-variable-secret-policy` импортируется из `@platform/lib/components/variables/platform-variable-secret-policy.js`. Источник контракта: `core/frontend/static/lib/components/variables/platform-variable-secret-policy.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-variable-editing.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для переменной секрета политики. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-variable-secret-policy` для переменной секрета политики; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/variables/platform-variable-secret-policy.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-variable-secret-policy` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `secret`, `sharedForExecution`, `readonly`, `disabled`.
- DOM-события из реализации: `change`.
- Значимые элементы шаблона: `button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- В режиме чтения политика видна, переход в другой режим заблокирован.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-variable-secret-policy');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-variable-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-variable-secret-policy/playwright.spec.py -v
```
