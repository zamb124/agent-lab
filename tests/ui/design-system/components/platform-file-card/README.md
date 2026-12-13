# File Card

`platform-file-card` импортируется из `@platform/lib/components/platform-file-card.js`. Источник контракта: `core/frontend/static/lib/components/platform-file-card.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для файла карточки. Реализация строит интерфейс на `platform-icon` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-file-card` для файла карточки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-file-card.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-file-card` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `fileName`, `mimeType`, `fileSize`, `sizeLabel`, `dateLabel`, `retentionLabel`, `typeLabel`, `selected`, `dropTarget`, `itemKind`, `itemKey`, `indexStatus`, `indexStatusLabel`, `hintIcon`, `hintIconLabel`.
- DOM-события из реализации: `open`, `activate`, `row-dragover`, `row-dragleave`, `row-drop`.
- Значимые элементы шаблона: `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Реализация не сопоставляет `KeyboardEvent.key` с конкретными клавишами. Доступность в шаблоне закреплена через `role`, `aria-label`, role `img`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-file-card');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-file-card/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-file-card/playwright.spec.py -v
```
