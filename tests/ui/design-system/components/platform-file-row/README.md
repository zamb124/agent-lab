# File Row

`platform-file-row` импортируется из `@platform/lib/components/platform-file-row.js`. Источник контракта: `core/frontend/static/lib/components/platform-file-row.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для файла строки. Реализация строит интерфейс на `platform-icon` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-file-row` для файла строки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-file-row.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-file-row` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `action`, `fileName`, `mimeType`, `fileSize`, `sizeLabel`, `dateLabel`, `retentionLabel`, `typeLabel`, `authorUserId`, `authorName`, `selected`, `selectable`, `draggable`, `dropTarget`, `itemKind`, `itemKey`, `indexStatus`, `indexStatusLabel`, `hintIcon`, `hintIconLabel`.
- DOM-события из реализации: `open`, `activate`, `select-toggle`, `row-dragstart`, `row-dragover`, `row-dragleave`, `row-drop`.
- Значимые элементы шаблона: `platform-icon`, `input`, `platform-user-chip`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- [Строка папки, размер и цель перетаскивания](../../../../frontend_core/browser/components/platform-file-row.spec.ts).

## Клавиатура и доступность

Имя файла — кнопка. По умолчанию Enter или пробел отправляют `open`. В режиме `action="browse"` клик или пробел выбирают, Enter или двойной клик открывают через `activate`. Режим `action="preview"` оставляет статичное имя. Действия в слоте `actions` независимы.

[Проверка общих действий](../../../../frontend_core/browser/components/file-entry.spec.ts)

## Мобильные устройства

В реализации есть responsive-правила: `(max-width: 767px)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-file-row');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-row/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-row/playwright.spec.py -v
```
