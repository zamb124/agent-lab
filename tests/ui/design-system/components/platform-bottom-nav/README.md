# Bottom Nav

`platform-bottom-nav` импортируется из `@platform/lib/components/layout/platform-bottom-nav.js`. Источник контракта: `core/frontend/static/lib/components/layout/platform-bottom-nav.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для нижней навигации. Реализация строит интерфейс на `button` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-bottom-nav` для нижней навигации; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/layout/platform-bottom-nav.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-bottom-nav` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `items`, `hideOnRoutes`.
- Внутренние состояния рендера: `_routeKey`, `_routes`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `button`, `platform-icon`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `role`, `aria-selected`, `aria-label`, role `tab`, role `tablist`.

## Мобильные устройства

В реализации есть responsive-правила: `(max-width: 767px)`. На этих условиях меняется только CSS-компоновка; свойства и события остаются теми же.

## Короткий пример

```js
const element = document.createElement('platform-bottom-nav');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-bottom-nav/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-bottom-nav/playwright.spec.py -v
```
