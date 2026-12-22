# Sidebar Nav Tree

`platform-sidebar-nav-tree` импортируется из `@platform/lib/components/layout/platform-sidebar-nav-tree.js`. Источник контракта: `core/frontend/static/lib/components/layout/platform-sidebar-nav-tree.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-service-shell.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для боковой панели навигации дерева. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-sidebar-nav-tree` для боковой панели навигации дерева; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/layout/platform-sidebar-nav-tree.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-sidebar-nav-tree` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `nodes`, `activeItemId`, `activePath`, `collapsed`, `storageScope`.
- DOM-события из реализации: `pick`.
- Значимые элементы шаблона: `button`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Схожие пути выделяют ровно один пункт. Сворачивание сохраняет имя группы и выбор.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-sidebar-nav-tree');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-service-shell.spec.ts
uv run pytest tests/ui/design-system/components/platform-sidebar-nav-tree/playwright.spec.py -v
```
