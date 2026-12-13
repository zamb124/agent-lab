# Sidebar

`platform-sidebar` импортируется из `@platform/lib/components/layout/platform-sidebar.js`. Источник контракта: `core/frontend/static/lib/components/layout/platform-sidebar.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для боковой панели. Реализация строит интерфейс на `platform-bottom-nav` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-sidebar` для боковой панели; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/layout/platform-sidebar.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-sidebar` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `collapsed`, `mobileOpen`, `logoSrc`, `logoText`, `logoOpensServices`, `width`, `collapsedWidth`, `mobileBreakpoint`.
- Внутренние состояния рендера: `_isMobile`.
- DOM-события из реализации: `collapse-change`, `mobile-change`.
- Значимые элементы шаблона: `platform-bottom-nav`, `platform-top-bar`, `platform-bottom-sheet`, `button`, `platform-icon`, `img`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-label`, `aria-expanded`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-sidebar');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-sidebar/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-sidebar/playwright.spec.py -v
```
