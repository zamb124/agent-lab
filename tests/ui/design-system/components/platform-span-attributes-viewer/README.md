# Span Attributes Viewer

`platform-span-attributes-viewer` импортируется из `@platform/lib/components/platform-span-attributes-viewer.js`. Источник контракта: `core/frontend/static/lib/components/platform-span-attributes-viewer.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-span-attributes-viewer.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для спана атрибутов просмотра. Реализация строит интерфейс на `details` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-span-attributes-viewer` для спана атрибутов просмотра; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-span-attributes-viewer.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-span-attributes-viewer` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `span`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `details`, `summary`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контракт запускает браузерные сценарии из [`platform-span-attributes-viewer.spec.ts`](../../../../frontend_core/browser/components/platform-span-attributes-viewer.spec.ts).

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `role`.

## Мобильные устройства

В реализации есть responsive-правила: `(max-width: 720px)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-span-attributes-viewer');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-span-attributes-viewer.spec.ts
uv run pytest tests/ui/design-system/components/platform-span-attributes-viewer/playwright.spec.py -v
```
