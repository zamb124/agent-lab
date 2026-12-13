# Bottom Sheet

`platform-bottom-sheet` импортируется из `@platform/lib/components/layout/platform-bottom-sheet.js`. Источник контракта: `core/frontend/static/lib/components/layout/platform-bottom-sheet.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для нижней панели. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-bottom-sheet` для нижней панели; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/layout/platform-bottom-sheet.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-bottom-sheet` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `open`, `closing`, `snap`, `heading`, `dismissible`.
- Внутренние состояния рендера: `_sheetId`, `_sheetKind`, `_dragOffset`, `_dragging`.
- Публичные методы: `renderBody`, `renderHeader`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `button`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Реализация явно сопоставляет `KeyboardEvent.key` со значениями `Escape`; это её клавиатурный контракт. Доступность в шаблоне закреплена через `aria-label`, `role`, `aria-modal`, role `dialog`, role `button`.

## Мобильные устройства

В реализации есть responsive-правила: `(prefers-reduced-motion: reduce)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-bottom-sheet');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-bottom-sheet/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-bottom-sheet/playwright.spec.py -v
```
