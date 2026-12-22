# Breadcrumbs

`platform-breadcrumbs` импортируется из `@platform/lib/components/platform-breadcrumbs.js`. Источник контракта: `core/frontend/static/lib/components/platform-breadcrumbs.ts`, `manifest.yaml` и `tests/frontend_core/browser/components/platform-breadcrumbs.spec.ts`.

## Назначение

Компонент предоставляет единый платформенный интерфейс для хлебных крошек. Реализация строит интерфейс на `platform-breadcrumbs` и связанных дочерних элементах.

## Когда использовать

- Используйте `platform-breadcrumbs` для хлебных крошек; это каноническая реализация данного интерфейса во всех SPA.
- Подключайте модуль `@platform/lib/components/platform-breadcrumbs.js` и выбирайте один из вариантов `manifest.yaml`.

## Когда не использовать

- Не используйте `platform-breadcrumbs` для данных, которые нельзя выразить перечисленными публичными свойствами.
- Не рассчитывайте на клавиши, события или mobile-перестройку, которых нет в реализации и контрактном тесте.
- Не дублируйте его шаблон локальным компонентом приложения.

## Публичный контракт

- Публичные реактивные свойства: `currentLabel`, `trail`, `compact`.
- Внутренние состояния рендера: `_separator`.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `platform-breadcrumbs`, `button`.

## Варианты и состояния

- `default` — манифест не передаёт свойства; сценарии: `render`.

Контрактные проверки:

- [Маршрут, подпись текущей страницы и промежуточные крошки](../../../../frontend_core/browser/components/platform-breadcrumbs.spec.ts).

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `aria-label`, `aria-current`, `aria-hidden`.

## Мобильные устройства

В реализации нет `@media`-веток. Компонент использует один DOM и один набор свойств на узких и широких экранах; ширину и переполнение определяют его CSS и контейнер.

## Короткий пример

```js
const element = document.createElement('platform-breadcrumbs');
container.append(element);
```

Пример использует только свойства варианта `default` из `manifest.yaml`.

## Визуальная демонстрация

`playwright.spec.py` загружает вариант `default` через UIKDS playground, ждёт видимый корень и записывает два именованных RU/EN шага через `ComponentDocRecorder`.

## Запуск тестов

```bash
npm run test:core-browser -- --files tests/frontend_core/browser/components/platform-breadcrumbs.spec.ts
uv run pytest tests/ui/design-system/components/platform-breadcrumbs/playwright.spec.py -v
```
