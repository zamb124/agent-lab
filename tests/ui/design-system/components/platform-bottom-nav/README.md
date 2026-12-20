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
- Активную вкладку определяет ближайший предок маршрута из состояния роутера.
- Реализация не отправляет собственных DOM-событий.
- Значимые элементы шаблона: `button`, `platform-icon`.

## Варианты и состояния

- Вариант `default` показывает две ссылки и кнопку профиля.

Контрактные проверки:

- Тест проверяет выбор родительской вкладки, скрытие на отдельных маршрутах, цикл в дереве и смену ориентации.

## Клавиатура и доступность

Собственного `keydown`-обработчика нет. В шаблоне используется нативный `<button>`, поэтому активацию Enter/Space и disabled-состояние обеспечивает браузер. Доступность в шаблоне закреплена через `role`, `aria-selected`, `aria-label`, role `tab`, role `tablist`.

## Мобильные устройства

Капсула видна до 767 px. При высоте до 600 px отступы уменьшаются. На ширине от 600 px и высоте до 480 px подписи располагаются справа от иконок. Высота области нажатия остаётся не меньше 48 px.

## Короткий пример

```js
const element = document.createElement('platform-bottom-nav');
element.items = [
    {key: 'home', routeKey: 'home', icon: 'box', labelKey: 'platform.menu.apps'},
    {key: 'profile', sheet: 'platform.service_switcher', icon: 'user', labelKey: 'platform.mobile_nav.profile'},
];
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
