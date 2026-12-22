# Top Bar

`platform-top-bar` импортируется из `@platform/lib/components/layout/platform-top-bar.js`. Источник контракта: `core/frontend/static/lib/components/layout/platform-top-bar.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-service-shell.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для верхней столбчатой. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-top-bar` для верхней столбчатой; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/layout/platform-top-bar.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-top-bar` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `titleKey`, `titleText`, `titleNamespace`, `hideBack`, `compact`.
- Внутренние состояния рендера: `_routeKey`, `_routes`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `button`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- При ширине 320 пикселей доступны возврат и действие. Отмена свайпа и открытый диалог блокируют переход.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-hidden`, `aria-label`.

## Мобильные устройства

В реализации есть responsive-правила: `(max-width: 767px)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-top-bar');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-service-shell.spec.ts
uv run pytest tests/ui/design-system/components/platform-top-bar/playwright.spec.py -v
```
