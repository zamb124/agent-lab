# Island

`platform-island` импортируется из `@platform/lib/components/layout/platform-island.js`. Источник контракта: `core/frontend/static/lib/components/layout/platform-island.ts`, `manifest.yaml` и `contract.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для контентной области. Реализация строит интерфейс на `platform-spinner` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-island` для контентной области; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/layout/platform-island.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-island` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `variant`, `padding`, `headerGlow`, `safeBottom`, `contentNoScroll`, `loading`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-spinner`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- Контрактный тест проверяет регистрацию custom element; отдельное интерактивное поведение тестом не закреплено.

## Клавиатура и доступность

Реализация не объявляет `keydown`/`keyup` и не создаёт собственную точку tab-фокуса. Клавиатурное управление принадлежит вложенным интерактивным компонентам, если они перечислены в шаблоне. Доступность в шаблоне закреплена через `aria-hidden`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-island');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:ui-components -- --files tests/ui/design-system/components/platform-island/contract.spec.ts
uv run pytest tests/ui/design-system/components/platform-island/playwright.spec.py -v
```
