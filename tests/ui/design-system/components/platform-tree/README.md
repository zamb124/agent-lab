# Tree

`platform-tree` импортируется из `@platform/lib/components/platform-tree.js`. Источник контракта: `core/frontend/static/lib/components/platform-tree.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-tree.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для дерева. Реализация строит интерфейс на `platform-tree` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-tree` для дерева; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-tree.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-tree` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Реализация не объявляет собственных реактивных свойств.
- Публичные методы: `revealNode`, `isExpanded`, `setExpanded`.
- DOM-события из реализации: `tree-toggle`, `tree-select`, `tree-action`, `tree-move`.
- Значимые элементы шаблона: `platform-tree`, `platform-popover`, `platform-menu`, `button`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-tree.spec.ts`](../../../../frontend_core/browser/components/platform-tree.spec.ts).

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Enter`, `ArrowDown`, `ArrowUp`, `ArrowLeft`, `ArrowRight`, ` `; это её клавиатурный контракт. Доступность в шаблоне закреплена через `role`, `aria-label`, `tabindex`, `aria-level`, `aria-selected`, `aria-expanded`, `aria-hidden`, `aria-haspopup`, role `tree`, role `menu`, role `treeitem`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-tree');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-tree.spec.ts
uv run pytest tests/ui/design-system/components/platform-tree/playwright.spec.py -v
```
