# File Table

`platform-file-table` импортируется из `@platform/lib/components/platform-file-table.js`. Источник контракта: `core/frontend/static/lib/components/platform-file-table.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для файла таблицы. Реализация строит интерфейс на `platform-icon` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-file-table` для файла таблицы; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-file-table.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-file-table` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `columns`, `sortKey`, `sortDir`, `selectable`, `allSelected`, `ariaLabel`.
- DOM-события из реализации: `sort-change`, `select-all-toggle`.
- Значимые элементы шаблона: `platform-icon`, `input`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Собственного обработчика клавиш нет; ввод и фокус опираются на нативный `<input>`. Дополнительные сочетания реализация не объявляет. Доступность в шаблоне закреплена через `role`, `aria-label`, role `columnheader`, role `grid`, role `row`, role `rowgroup`.

## Мобильные устройства

В реализации есть responsive-правила: `(max-width: 767px)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-file-table');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-table/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-table/playwright.spec.py -v
```
