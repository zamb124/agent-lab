# Modal Search Field

`platform-modal-search-field` импортируется из `@platform/lib/components/platform-modal-search-field.js`. Источник контракта: `core/frontend/static/lib/components/platform-modal-search-field.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-modal-search-field.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для быстрого поиска в панели или диалоге. Реализация строит интерфейс на `platform-field` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-modal-search-field` для быстрого поиска в панели или диалоге; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-modal-search-field.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-modal-search-field` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `value`, `placeholder`, `accessibleName`, `layout`.
- DOM-события из реализации: `change` → `event.detail.value`.
- Значимые элементы шаблона: `platform-field`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-modal-search-field.spec.ts`](../../../../frontend_core/browser/components/platform-modal-search-field.spec.ts).

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Собственных `role`/`aria-*` атрибутов реализация не задаёт.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-modal-search-field');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-modal-search-field.spec.ts
uv run pytest tests/ui/design-system/components/platform-modal-search-field/playwright.spec.py -v
```
