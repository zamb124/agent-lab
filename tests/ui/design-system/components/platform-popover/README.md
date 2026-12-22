# Popover

`platform-popover` импортируется из `@platform/lib/components/platform-popover.js`. Источник контракта: `core/frontend/static/lib/components/platform-popover.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-popover.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для всплывающей панели. Реализация строит интерфейс на `platform-popover` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-popover` для всплывающей панели; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-popover.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-popover` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `anchor`, `open`, `placement`, `offset`, `trigger`, `role`, `matchWidth`, `flip`, `shift`, `closeOnScroll`, `dismissOnOutside`, `constrainHeight`, `viewportPadding`.
- Внутренние состояния рендера: `_placement`.
- Публичные методы: `reposition`, `show`, `hide`, `toggle`.
- DOM-события из реализации: `popover-open`, `popover-close`, `popover-dismiss`.
- Значимые элементы шаблона: `platform-popover`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-popover.spec.ts`](../../../../frontend_core/browser/components/platform-popover.spec.ts).

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `role`, role `menu`, role `tooltip`, role `dialog`.

## Мобильные устройства

В реализации есть responsive-правила: `(prefers-reduced-motion: reduce)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-popover');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-popover.spec.ts
uv run pytest tests/ui/design-system/components/platform-popover/playwright.spec.py -v
```
