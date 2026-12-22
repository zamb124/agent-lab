# Schema Parameter Card

`platform-schema-parameter-card` импортируется из `@platform/lib/components/schema/platform-schema-parameter-card.js`. Источник контракта: `core/frontend/static/lib/components/schema/platform-schema-parameter-card.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-parameter-editing.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для схемы параметра карточки. Реализация строит интерфейс на `platform-field` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-schema-parameter-card` для схемы параметра карточки; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/schema/platform-schema-parameter-card.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-schema-parameter-card` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `row`, `index`, `readonly`, `canMoveUp`, `canMoveDown`.
- DOM-события из реализации: `row-change`, `row-move`, `row-remove`.
- Значимые элементы шаблона: `platform-field`, `platform-icon`, `platform-switch`, `platform-button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Конфликт имён и его исправление проверяются в редакторе схемы с сохранением соседней строки.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `aria-label`.

## Мобильные устройства

В реализации есть responsive-правила: `(max-width: 767px)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-schema-parameter-card');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-parameter-editing.spec.ts
uv run pytest tests/ui/design-system/components/platform-schema-parameter-card/playwright.spec.py -v
```
