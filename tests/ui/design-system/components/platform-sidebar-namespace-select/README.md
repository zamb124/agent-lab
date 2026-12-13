# Sidebar Namespace Select

`platform-sidebar-namespace-select` импортируется из `@platform/lib/components/layout/platform-sidebar-namespace-select.js`. Источник контракта: `core/frontend/static/lib/components/layout/platform-sidebar-namespace-select.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для боковой панели пространства select. Реализация строит интерфейс на `platform-field` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-sidebar-namespace-select` для боковой панели пространства select; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/layout/platform-sidebar-namespace-select.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-sidebar-namespace-select` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `label`, `value`, `disabled`, `config`, `showEdit`, `showAdd`, `editTitle`, `addTitle`, `editIcon`, `fieldClass`, `pillDensity`.
- DOM-события из реализации: `change`, `edit-request`, `add-request`.
- Значимые элементы шаблона: `platform-field`, `button`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-label`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-sidebar-namespace-select');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-sidebar-namespace-select/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-sidebar-namespace-select/playwright.spec.py -v
```
